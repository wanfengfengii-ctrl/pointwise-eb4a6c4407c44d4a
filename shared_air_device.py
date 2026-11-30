import argparse
from dataclasses import asdict, dataclass
from http.server import ThreadingHTTPServer
import json
from pathlib import Path

from output.http import RadioRequestHandler, build_service, identifier, integer
from schedule.clock import ClockRegression
from storage import Database, MAX_INTEGER


class DeviceReplyLost(RuntimeError):
    pass


@dataclass(frozen=True)
class SpeakerCommand:
    operation_id: str
    program_id: str
    feed: str
    source_no: int
    start_tick: int
    duration: int
    content: str


class Speaker:
    def __init__(self, database):
        self.database = database

    def initialize(self):
        with self.database.transaction(write=True) as connection:
            connection.execute('CREATE TABLE IF NOT EXISTS speaker_clock (id INTEGER PRIMARY KEY, tick INTEGER NOT NULL)')
            connection.execute('INSERT OR IGNORE INTO speaker_clock VALUES (1, 0)')
            connection.execute('CREATE TABLE IF NOT EXISTS speaker_commands (operation_id TEXT PRIMARY KEY, body TEXT NOT NULL)')
            connection.execute(
                'CREATE TABLE IF NOT EXISTS speaker_faults (operation_id TEXT PRIMARY KEY, '
                'hold INTEGER NOT NULL, lose INTEGER NOT NULL, hide INTEGER NOT NULL)'
            )
            connection.execute(
                'CREATE TABLE IF NOT EXISTS speaker_results (sequence INTEGER PRIMARY KEY, '
                'operation_id TEXT UNIQUE NOT NULL REFERENCES speaker_commands, status TEXT NOT NULL)'
            )

    def now(self, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.now(reader)
        return connection.execute('SELECT tick FROM speaker_clock WHERE id = 1').fetchone()['tick']

    def set_tick(self, tick):
        if type(tick) is not int or not 0 <= tick <= MAX_INTEGER:
            raise ValueError('invalid speaker tick')
        with self.database.transaction(write=True) as connection:
            if tick < self.now(connection):
                raise ClockRegression('speaker clock cannot go backwards')
            connection.execute('UPDATE speaker_clock SET tick = ? WHERE id = 1', (tick,))

    def set_fault(self, operation_id, *, hold, lose, hide):
        with self.database.transaction(write=True) as connection:
            connection.execute(
                'INSERT INTO speaker_faults VALUES (?, ?, ?, ?) ON CONFLICT (operation_id) DO UPDATE SET '
                'hold = excluded.hold, lose = excluded.lose, hide = excluded.hide',
                (operation_id, hold, lose, hide),
            )

    @staticmethod
    def _fault(connection, operation_id):
        row = connection.execute(
            'SELECT hold, lose, hide FROM speaker_faults WHERE operation_id = ?', (operation_id,)
        ).fetchone()
        return tuple(row) if row is not None else (False, False, False)

    @staticmethod
    def _result(row):
        if row is None:
            return {'status': 'absent'}
        command = json.loads(row['body'])
        result = {'status': row['status'], **command}
        if row['status'] == 'played':
            sequence = row['sequence']
            result['device_receipt_id'] = f'speaker-{sequence}'
            result['end_tick'] = command['start_tick'] + command['duration']
        return result

    def _read_result(self, connection, operation_id):
        row = connection.execute(
            'SELECT sequence, status, body FROM speaker_results JOIN speaker_commands USING (operation_id) '
            'WHERE operation_id = ?', (operation_id,),
        ).fetchone()
        return self._result(row)

    def lookup(self, operation_id):
        with self.database.transaction() as connection:
            if self._fault(connection, operation_id)[2]:
                return {'status': 'unknown'}
            return self._read_result(connection, operation_id)

    def _commit(self, connection, command):
        status = 'played' if self.now(connection) == command.start_tick else 'expired'
        connection.execute('INSERT INTO speaker_results (operation_id, status) VALUES (?, ?)',
                           (command.operation_id, status))

    def _send(self, operation_id, *, command=None, from_buffer=False):
        with self.database.transaction(write=True) as connection:
            row = connection.execute('SELECT body FROM speaker_commands WHERE operation_id = ?',
                                     (operation_id,)).fetchone()
            if row is None:
                if command is None:
                    raise KeyError('unknown device command')
                connection.execute('INSERT INTO speaker_commands VALUES (?, ?)',
                                   (operation_id, json.dumps(asdict(command))))
            else:
                bound = SpeakerCommand(**json.loads(row['body']))
                if command is not None and command != bound:
                    raise ValueError('device command already bound')
                command = bound
            hold, lose, hide = self._fault(connection, operation_id)
            result = self._read_result(connection, operation_id)
            lost = False
            if result['status'] == 'absent':
                if hold and not from_buffer:
                    return {'status': 'unknown'}
                self._commit(connection, command)
                result = self._read_result(connection, operation_id)
                lost = lose and result['status'] == 'played'
        if lost:
            raise DeviceReplyLost(operation_id)
        return {'status': 'unknown'} if hide else result

    def submit(self, command):
        if not (type(command.start_tick) is int and type(command.duration) is int
                and 0 <= command.start_tick < command.start_tick + command.duration <= MAX_INTEGER):
            raise ValueError('invalid speaker interval')
        return self._send(command.operation_id, command=command)

    def deliver(self, operation_id):
        return self._send(operation_id, from_buffer=True)

    def snapshot(self):
        with self.database.transaction() as connection:
            rows = connection.execute(
                'SELECT sequence, status, body FROM speaker_results JOIN speaker_commands USING (operation_id) '
                'WHERE status = ? ORDER BY sequence', ('played',),
            )
            return {'tick': self.now(connection), 'played': [self._result(row) for row in rows]}


class SpeakerHandler(RadioRequestHandler):
    def _route(self, method, parts, query):
        if method == 'GET' and parts == ('health',):
            return 200, {'status': 'ready'}
        if parts != ('speaker-sim',):
            return super()._route(method, parts, query)
        speaker = self.server.radio.speaker
        fixtures = self.server.radio.fixtures
        if method == 'GET':
            return 200, speaker.snapshot() if fixtures else {'tick': speaker.now()}
        data = self._read_object()
        action = identifier(data, 'action')
        if action == 'tick':
            speaker.set_tick(integer(data, 'tick'))
            return 200, {'tick': speaker.now()}
        if not fixtures:
            raise KeyError('unknown simulator action')
        operation_id = identifier(data, 'operation_id')
        if action == 'fault':
            flags = {name: data.get(name, False) for name in ('hold', 'lose', 'hide')}
            if any(type(value) is not bool for value in flags.values()):
                raise ValueError('speaker fault flags must be booleans')
            speaker.set_fault(operation_id, **flags)
            return 200, {'operation_id': operation_id, **flags}
        if action == 'deliver':
            try:
                return 200, speaker.deliver(operation_id)
            except DeviceReplyLost:
                return 200, {'status': 'unknown'}
        raise ValueError('unknown simulator action')


def serve_with_speaker(data_directory, *, host='127.0.0.1', port=8765, fixtures=False):
    if host != '127.0.0.1':
        raise ValueError('radio service requires a loopback address')
    radio = build_service(data_directory, fixtures=fixtures)
    radio.speaker = Speaker(Database(Path(data_directory) / 'speaker.sqlite3'))
    radio.speaker.initialize()
    server = ThreadingHTTPServer((host, port), SpeakerHandler)
    server.radio = radio
    return server


def main():
    parser = argparse.ArgumentParser(description='Dual-feed radio with a local speaker simulator')
    parser.add_argument('--data', type=Path, default=Path('station-data'))
    parser.add_argument('--host', choices=['127.0.0.1'], default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--fixtures', action='store_true')
    args = parser.parse_args()
    with serve_with_speaker(args.data, host=args.host, port=args.port, fixtures=args.fixtures) as server:
        print(f'Radio service listening on {args.host}:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
