from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.parse import quote, urlencode

from output.http import build_service, serve


SHIFT_SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'shift.json'


class RadioSession:
    def __init__(self, data, *, fixtures=True):
        self.data = data
        self.fixtures = fixtures
        self.start()

    def start(self):
        self.server = serve(build_service(self.data, fixtures=self.fixtures), 0)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def restart(self):
        self.close()
        self.start()

    def request(self, method, path, body=None):
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        payload = None if body is None else json.dumps(body).encode('utf-8')
        try:
            connection.request(method, path, body=payload, headers={'Content-Type': 'application/json'})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def expect(self, status, method, path, body=None):
        actual, result = self.request(method, path, body)
        if actual != status:
            raise AssertionError(f'{method} {path}: expected {status}, received {actual}: {result}')
        return result

    def freeze(self, program_id, durations, clips=None, *, status=201):
        clip_ids = clips if clips is not None else ['bed'] * len(durations)
        segments = [{'clip_id': clip, 'duration': duration}
                    for clip, duration in zip(clip_ids, durations, strict=True)]
        return self.expect(status, 'POST', '/programs', {'program_id': program_id, 'segments': segments})

    def install(self, feed, program_id, start_tick, delay=0, *, status=201):
        return self.expect(status, 'POST', f'/feeds/{feed}/programs',
                           {'program_id': program_id, 'start_tick': start_tick, 'delay': delay})

    def load_shift(self):
        sample = json.loads(SHIFT_SAMPLE.read_text(encoding='utf-8'))
        segments = [{'clip_id': item['clip_id'], 'duration': item['duration']}
                    for item in sample['segments'] for _ in range(item.get('repeat', 1))]
        program_id = sample['program_id']
        self.expect(201, 'POST', '/programs', {'program_id': program_id, 'segments': segments})
        return {feed: self.install(feed, program_id, sample['start_tick'], delay)
                for feed, delay in sample['delays'].items()}

    def advance(self, feed, target, *, status=200):
        return self.expect(status, 'POST', f'/feeds/{feed}/advance', {'target_tick': target})

    def played(self, feed, program_id, *, status=200):
        query = urlencode({'program_id': program_id})
        return self.expect(status, 'GET', f'/feeds/{feed}/played?{query}')

    def cut(self, request_id, program_id, source_no, *, status=200):
        return self.expect(status, 'POST', '/cuts',
                           {'request_id': request_id, 'program_id': program_id, 'source_no': source_no})

    def cut_status(self, request_id, *, status=200):
        return self.expect(status, 'GET', f'/cuts/{quote(request_id, safe="")}')

    def control(self, operation, feed, program_id, source_no):
        return self.expect(200, 'POST', '/controls', {'operation': operation, 'feed': feed,
                           'program_id': program_id, 'source_no': source_no})

    def seal(self, report_id, program_id, *, status=200):
        return self.expect(status, 'POST', '/reviews', {'report_id': report_id, 'program_id': program_id})

    def report(self, report_id, *, status=200):
        return self.expect(status, 'GET', f'/reviews/{quote(report_id, safe="")}')


class RadioCase(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix='liuqiao-test-')
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        self.radio = RadioSession(self.data)
        self.addCleanup(self.radio.close)


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': paths, 'oracle': oracle,
    }, ensure_ascii=False, sort_keys=True))


def run_demo():
    with TemporaryDirectory(prefix='liuqiao-demo-') as directory:
        radio = RadioSession(Path(directory))
        try:
            schedules = radio.load_shift()
            for feed, before in (('fast', 141), ('slow', 144)):
                radio.advance(feed, before)
            radio.control('hold_action', 'fast', 'A', 42)
            blocked = radio.advance('fast', 142)
            if (blocked['status'], blocked['tick'], blocked['played']) != ('pending', 141, []):
                raise AssertionError(blocked)
            cut = radio.cut('C42', 'A', 42)
            radio.control('release', 'fast', 'A', 42)
            radio.advance('fast', 145)
            partial = radio.seal('morning', 'A')
            radio.advance('slow', 148)
            report = radio.seal('morning', 'A')
            windows = {feed: [plan['slots'][41][key] for key in ('start_tick', 'end_tick')]
                       for feed, plan in schedules.items()}
            expected_windows = {'fast': [142, 145], 'slow': [145, 148]}
            row = report['rows'][41]
            actual = {'cut': cut['status'], 'comparison': row['comparison'],
                      'clips': {feed: entry['content'] for feed, entry in row['actual'].items()},
                      'partial': partial['status'], 'report': report['status']}
            expected = {'cut': 'success', 'comparison': 'both_silence',
                        'clips': {'fast': 'silence:3', 'slow': 'silence:3'},
                        'partial': 'pending', 'report': 'sealed'}
            radio.restart()
            if windows != expected_windows or actual != expected or radio.report('morning') != report:
                raise AssertionError({'windows': windows, 'result': actual})
            scenario('T5.held_original', {'program_id': 'A', 'source_no': 42, 'start_tick': 100,
                     'delays': [0, 3], 'prefix_lengths': [1] * 40 + [2], 'duration': 3},
                     expected_windows, windows, expected, actual,
                     ['schedule/slots.py', 'edit/coordination.py', 'output/play.py', 'review/seal.py'],
                     '100 + 40 + 2 gives 142; add each delay and three beats of silence')
        finally:
            radio.close()


if __name__ == '__main__':
    run_demo()
