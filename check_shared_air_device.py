import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from shared_air_device import DeviceReplyLost, SpeakerCommand, serve_with_speaker
from tests.support import RadioSession


class SpeakerSession(RadioSession):
    def start(self):
        self.server = serve_with_speaker(self.data, port=0, fixtures=self.fixtures)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()

    def sim(self, action, **fields):
        return self.expect(200, 'POST', '/speaker-sim', {'action': action, **fields})

    def speaker_log(self):
        return self.expect(200, 'GET', '/speaker-sim')['played']

    def air(self, status, feed, operation_id):
        return self.expect(status, 'POST', '/shared-air', {
            'program_id': 'P', 'feed': feed, 'operation_id': operation_id,
        })

    def air_status(self, feed):
        return self.expect(200, 'GET', f'/shared-air?program_id=P&feed={feed}')


@contextmanager
def session():
    with TemporaryDirectory(prefix='radio-speaker-') as directory:
        station = SpeakerSession(Path(directory))
        try:
            yield station
        finally:
            station.close()


def raw(operation_id, feed, tick):
    return SpeakerCommand(operation_id, 'P', feed, 1, tick, 3, 'audio:morning-intro')


def windows(station):
    return [(row['start_tick'], row['end_tick']) for row in station.speaker_log()]


def check_device():
    with session() as station:
        assert station.expect(200, 'GET', '/health') == {'status': 'ready'}
        device = station.server.radio.speaker
        station.sim('tick', tick=10)
        station.sim('fault', operation_id='F', lose=True, hide=True)
        try:
            device.submit(raw('F', 'fast', 10))
        except DeviceReplyLost:
            pass
        else:
            raise AssertionError('device response was not lost')
        assert windows(station) == [(10, 13)]
        station.sim('fault', operation_id='Q', hold=True)
        assert device.submit(raw('Q', 'slow', 10)) == {'status': 'unknown'}
        assert device.lookup('Q') == {'status': 'absent'}
        station.restart()
        device = station.server.radio.speaker
        assert device.lookup('F') == {'status': 'unknown'}
        station.sim('tick', tick=11)
        assert station.sim('deliver', operation_id='Q')['status'] == 'expired'
        station.sim('fault', operation_id='F')
        assert device.lookup('F') == device.submit(raw('F', 'fast', 10))
        assert windows(station) == [(10, 13)]
        print('speaker simulator: held command expired, lost receipt recovered', windows(station))


def install_trial(station, slow_first=11):
    station.freeze('P', [3], ['intro'])
    for name, first, last in (('fast', 10, 10), ('slow', slow_first, 13)):
        station.expect(201, 'POST', f'/feeds/{name}/programs', {
            'program_id': 'P', 'start_tick': first, 'delay': 0,
            'shared_air': {'latest_tick': last},
        })
    for name, first in (('fast', 10), ('slow', slow_first)):
        assert station.advance(name, first)['played'] == []
    assert not station.speaker_log()


def check_trial_loss():
    with session() as station:
        install_trial(station)
        station.cut('C', 'P', 1, status=409)
        assert station.control('replay', 'fast', 'P', 1)['status'] == 'pending'
        station.sim('tick', tick=10)
        station.sim('fault', operation_id='F', lose=True, hide=True)
        assert station.air(202, 'fast', 'F')['status'] == 'pending'
        station.sim('tick', tick=11)
        status, body = station.request('POST', '/shared-air', {
            'program_id': 'P', 'feed': 'slow', 'operation_id': 'S11',
        })
        assert status in (202, 409), (status, body)
        assert windows(station) == [(10, 13)]
        station.sim('tick', tick=13)
        slow = station.air(200, 'slow', 'S13')
        assert slow['status'] == 'played'
        assert windows(station) == [(10, 13), (13, 16)]
        partial = station.seal('R', 'P')
        assert partial['status'] == 'pending'
        assert partial['missing'] == [{'source_no': 1, 'feed': 'fast'}]
        station.restart()
        station.sim('fault', operation_id='F')
        fast = station.air(200, 'fast', 'F')
        assert fast['status'] == 'played' and fast['start_tick'] == 10
        station.air(409, 'slow', 'F')
        report = station.seal('R', 'P')
        assert report['status'] == 'sealed'
        actual = report['rows'][0]['actual']
        for feed, first, last, result in (('fast', 10, 13, fast), ('slow', 13, 16, slow)):
            assert (actual[feed]['start_tick'], actual[feed]['end_tick']) == (first, last)
            assert actual[feed]['device_receipt_id'] == result['device_receipt_id']
            assert station.played(feed, 'P')[0]['device_receipt_id'] == result['device_receipt_id']
        station.restart()
        assert station.report('R') == report
        assert windows(station) == [(10, 13), (13, 16)]


def check_trial_miss():
    with session() as station:
        install_trial(station)
        station.sim('tick', tick=10)
        station.sim('fault', operation_id='F', hold=True, hide=True)
        station.air(202, 'fast', 'F')
        station.sim('tick', tick=11)
        station.sim('deliver', operation_id='F')
        assert not station.speaker_log()
        assert station.air_status('fast')['status'] == 'pending'
        station.sim('fault', operation_id='F')
        assert station.air_status('fast')['status'] == 'missed'
        station.sim('tick', tick=13)
        station.air(200, 'slow', 'S')
        report = station.seal('R', 'P')
        assert report['status'] == 'sealed'
        missed = report['rows'][0]['actual']['fast']
        assert missed['status'] == 'missed' and 'device_receipt_id' not in missed
        assert station.played('fast', 'P') == []
        assert windows(station) == [(13, 16)]


def check_trial_race():
    with session() as station:
        install_trial(station, slow_first=10)
        station.sim('tick', tick=10)
        feeds = ('fast', 'slow')

        def start(feed):
            return station.request('POST', '/shared-air', {
                'program_id': 'P', 'feed': feed, 'operation_id': feed,
            })

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = dict(zip(feeds, executor.map(start, feeds)))
        winners = [feed for feed, (code, _) in responses.items() if code == 200]
        assert len(winners) == 1, responses
        assert all(code in (200, 202, 409) for code, _ in responses.values()), responses
        winner = winners[0]
        assert windows(station) == [(10, 13)]
        station.restart()
        assert station.air(200, winner, winner) == responses[winner][1]
        assert windows(station) == [(10, 13)]


def main():
    parser = argparse.ArgumentParser(description='Check the radio speaker fixture or run the trial walkthrough')
    parser.add_argument('--trial', action='store_true')
    if parser.parse_args().trial:
        check_trial_loss()
        check_trial_miss()
        check_trial_race()
        print('shared-air trial: separated intervals, missed route, single same-tick winner')
    else:
        check_device()


if __name__ == '__main__':
    main()
