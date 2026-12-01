import argparse
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import RLock
from urllib.parse import parse_qs, unquote, urlsplit

from air.service import AirConflict, SharedAirService
from air.store import AirStore
from edit.coordination import CutCoordinator
from edit.intake import CutRequestConflict, get_cut_status, request_cut
from edit.orders import OrderStore
from output.advance import FeedOutput, PlaybackControls, ReplyLost, advance_feed
from output.eligibility import SlotEligibility
from output.history import list_played
from output.play import PlaybackPending
from output.receipts import ReceiptStore
from program.catalog import ProgramCatalog
from program.clips import ApprovedClip
from program.freeze import freeze_program
from program.store import ProgramExists, ProgramStore
from review.reports import ReportConflict, ReportStore
from review.seal import seal_review
from schedule.clock import ClockRegression, FeedClock
from schedule.install import InstallConflict, install_program
from schedule.lineup import FEEDS, LineupStore, require_feed
from schedule.queue import PlaybackQueue
from storage import MAX_INTEGER, Database


CATALOG_SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'catalog.json'


@dataclass
class RadioService:
    programs: ProgramStore
    catalog: ProgramCatalog
    feeds: dict[str, FeedOutput]
    orders: OrderStore
    coordinator: CutCoordinator
    reports: ReportStore
    air_store: AirStore
    air: SharedAirService
    desk_lock: RLock
    fixtures: bool
    speaker: object = None

    @property
    def receipt_stores(self):
        return {name: feed.receipts for name, feed in self.feeds.items()}

    def feed(self, name):
        return self.feeds[require_feed(name)]


def build_service(data_directory, *, fixtures=False):
    root = Path(data_directory)
    root.mkdir(parents=True, exist_ok=True)
    desk = Database(root / 'desk.sqlite3')
    programs = ProgramStore(desk)
    programs.initialize([ApprovedClip(**item) for item in json.loads(CATALOG_SAMPLE.read_text(encoding='utf-8'))])
    orders = OrderStore(desk)
    orders.initialize()
    reports = ReportStore(desk)
    reports.initialize()
    air_store = AirStore(desk)
    air_store.initialize()

    feeds = {}
    for name in FEEDS:
        database = Database(root / f'{name}.sqlite3')
        lineup = LineupStore(name, database)
        clock = FeedClock(database)
        queue = PlaybackQueue(database)
        receipts = ReceiptStore(name, database)
        eligibility = SlotEligibility(database, receipts)
        controls = PlaybackControls(database, fixtures)
        for store in (lineup, clock, queue, receipts, eligibility, controls):
            store.initialize()
        feeds[name] = FeedOutput(lineup, clock, queue, receipts, eligibility, controls)
    coordinator = CutCoordinator(orders, feeds)
    coordinator.resume_deliveries()

    from shared_air_device import Speaker
    speaker = Speaker(Database(root / 'speaker.sqlite3'))
    speaker.initialize()
    service = RadioService(
        programs, ProgramCatalog(programs), feeds, orders, coordinator, reports, air_store,
        None, RLock(), fixtures, speaker,
    )
    service.air = SharedAirService(service.catalog, air_store, feeds, lambda: service.speaker)
    return service

def identifier(data, name):
    value = data.get(name)
    if not isinstance(value, str) or not value or '\x00' in value:
        raise ValueError(f'{name} must be a nonempty string without a NUL character')
    return value


def integer(data, name, minimum=0):
    value = data.get(name)
    if type(value) is not int or not minimum <= value <= MAX_INTEGER:
        raise ValueError(f'{name} must be an integer from {minimum} to {MAX_INTEGER}')
    return value


class RadioRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _read_object(self):
        size = int(self.headers.get('Content-Length', '0'))
        if size <= 0:
            raise ValueError('request requires a JSON object')
        body = json.loads(self.rfile.read(size))
        if not isinstance(body, dict):
            raise ValueError('request requires a JSON object')
        return body

    def _send(self, status, body):
        encoded = json.dumps(body, ensure_ascii=True).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _handle(self, method):
        url = urlsplit(self.path)
        parts = tuple(unquote(part) for part in url.path.removeprefix('/').split('/'))
        try:
            status, body = self._route(method, parts, url.query)
        except ReplyLost:
            self.close_connection = True
            return
        except KeyError as error:
            status, body = 404, {'error': str(error.args[0])}
        except (AirConflict, ClockRegression, CutRequestConflict, InstallConflict,
                ProgramExists, ReportConflict) as error:
            status, body = 409, {'error': str(error)}
        except ValueError as error:
            status, body = 422, {'error': str(error)}
        self._send(status, body)

    def _route(self, method, parts, query):
        service = self.server.radio
        if method == 'GET':
            match parts:
                case ('feeds', feed, 'played'):
                    values = parse_qs(query, keep_blank_values=True).get('program_id', [])
                    if len(values) != 1 or not values[0]:
                        raise ValueError('provide exactly one program_id')
                    records = list_played(service.catalog, service.receipt_stores, feed, values[0])
                    return 200, [record.to_dict() for record in records]
                case ('cuts', request_id):
                    with service.desk_lock:
                        return 200, get_cut_status(service.orders, service.coordinator, request_id)
                case ('reviews', report_id):
                    return 200, service.reports.get_sealed(report_id)
                case ('shared-air',):
                    values = parse_qs(query, keep_blank_values=True)
                    program_values = values.get('program_id', [])
                    feed_values = values.get('feed', [])
                    if len(program_values) != 1 or not program_values[0] \
                            or len(feed_values) != 1 or not feed_values[0]:
                        raise ValueError('provide exactly one program_id and feed')
                    with service.desk_lock:
                        return 200, service.air.status(program_values[0],
                                                       require_feed(feed_values[0]))
                case _:
                    raise KeyError('unknown endpoint')

        data = self._read_object()
        match parts:
            case ('programs',):
                return 201, freeze_program(service.programs, identifier(data, 'program_id'), data.get('segments'))
            case ('feeds', name, 'programs'):
                feed = service.feed(name)
                with feed.lock:
                    return 201, install_program(
                        service.catalog, feed.lineup, feed.clock, service.air_store, service.orders,
                        identifier(data, 'program_id'), integer(data, 'start_tick'),
                        integer(data, 'delay'), data.get('shared_air'))
            case ('feeds', name, 'advance'):
                return 200, advance_feed(service.feed(name), integer(data, 'target_tick')).to_dict()
            case ('cuts',):
                with service.desk_lock:
                    return 200, request_cut(service.catalog, service.orders, service.coordinator,
                                            service.air_store, identifier(data, 'request_id'),
                                            identifier(data, 'program_id'),
                                            integer(data, 'source_no', -MAX_INTEGER - 1))
            case ('reviews',):
                with service.desk_lock:
                    return 200, seal_review(service.catalog, service.receipt_stores, service.feeds,
                                            service.orders, service.reports,
                                            identifier(data, 'report_id'),
                                            identifier(data, 'program_id'))
            case ('shared-air',):
                with service.desk_lock:
                    code, body = service.air.request(
                        identifier(data, 'program_id'), require_feed(identifier(data, 'feed')),
                        identifier(data, 'operation_id'))
                    return code, body
            case ('controls',) if service.fixtures:
                return 200, self._control(service, data)
            case _:
                raise KeyError('unknown endpoint')

    @staticmethod
    def _control(service, data):
        feed = service.feed(identifier(data, 'feed'))
        program_id = identifier(data, 'program_id')
        source_no = integer(data, 'source_no', -MAX_INTEGER - 1)
        service.catalog.get_source(program_id, source_no)
        operation = identifier(data, 'operation')
        if operation == 'replay':
            slot = feed.lineup.find_slot(program_id, source_no)
            if slot is None:
                raise KeyError('slot is not installed')
            try:
                receipt, new = feed.replay(slot)
            except PlaybackPending:
                return {'status': 'pending', 'new': False}
            return {'status': 'played', 'new': new, 'receipt': receipt.to_dict()}
        feed.controls.set_mode((program_id, source_no), operation)
        return {'operation': operation, 'feed': feed.lineup.feed,
                'program_id': program_id, 'source_no': source_no}

    def do_GET(self):
        self._handle('GET')

    def do_POST(self):
        self._handle('POST')


def serve(service, port=8765):
    server = ThreadingHTTPServer(('127.0.0.1', port), RadioRequestHandler)
    server.radio = service
    return server


def main():
    parser = argparse.ArgumentParser(description='Local dual-feed radio service')
    parser.add_argument('--data', type=Path, default=Path('station-data'))
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--fixtures', action='store_true')
    args = parser.parse_args()
    with serve(build_service(args.data, fixtures=args.fixtures), args.port) as server:
        print(f'Radio service listening on 127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
