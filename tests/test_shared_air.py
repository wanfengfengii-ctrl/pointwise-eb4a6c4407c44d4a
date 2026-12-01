import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from check_shared_air_device import SpeakerSession, install_trial
from tests.support import RadioCase


class SharedAirCase(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(prefix='radio-air-')
        self.addCleanup(self.directory.cleanup)
        self.station = SpeakerSession(Path(self.directory.name), fixtures=True)
        self.addCleanup(self.station.close)

    def air(self, status, feed, operation_id):
        return self.station.air(status, feed, operation_id)

    def air_status(self, feed):
        return self.station.air_status(feed)


class TestSharedAirRules(SharedAirCase):
    def test_window_and_identity_conflicts(self):
        install_trial(self.station)
        self.station.sim('tick', tick=9)
        # Outside the window on the early side is a hard conflict.
        self.air(409, 'fast', 'early')
        self.station.sim('tick', tick=10)
        self.station.sim('fault', operation_id='F', hide=True)
        assert self.air(202, 'fast', 'F')['status'] == 'pending'
        # Same operation id rebound to another feed is rejected.
        self.air(409, 'slow', 'F')
        self.station.sim('tick', tick=11)
        # Same id keeps the original request tick and identity.
        repeated = self.air(202, 'fast', 'F')
        assert repeated == {'program_id': 'P', 'feed': 'fast', 'source_no': 1,
                            'status': 'pending'}
        status, _ = self.station.request('POST', '/shared-air', {
            'program_id': 'P', 'feed': 'slow', 'operation_id': 'F'})
        assert status == 409

    def test_query_statuses_and_played_only_lists_real_airings(self):
        install_trial(self.station)
        waiting = self.air_status('fast')
        assert waiting == {'program_id': 'P', 'feed': 'fast', 'source_no': 1,
                           'status': 'waiting'}
        self.station.sim('tick', tick=10)
        self.station.sim('fault', operation_id='F', hide=True)
        self.air(202, 'fast', 'F')
        assert self.air_status('fast')['status'] == 'pending'
        assert self.station.played('fast', 'P') == []
        self.station.sim('fault', operation_id='F')
        played = self.air_status('fast')
        assert played['status'] == 'played'
        assert played['device_receipt_id'] == 'speaker-1'
        assert (played['start_tick'], played['end_tick']) == (10, 13)
        # Re-opening with the same id re-claims the original device receipt.
        assert self.air(200, 'fast', 'F') == played
        # A second airing for the same program/feed must never happen.
        self.station.sim('tick', tick=10)
        self.air(409, 'fast', 'again')
        rows = self.station.played('fast', 'P')
        assert len(rows) == 1 and rows[0]['device_receipt_id'] == 'speaker-1'

    def test_missed_window_requires_expired_command(self):
        install_trial(self.station)
        self.station.sim('tick', tick=10)
        self.station.sim('fault', operation_id='F', hold=True, hide=True)
        self.air(202, 'fast', 'F')
        self.station.sim('tick', tick=14)
        # Past the window but the held command could still arrive: stays pending.
        assert self.air_status('fast')['status'] == 'pending'
        self.station.sim('deliver', operation_id='F')
        # Delivery after the original tick cannot make sound; once visible it is missed.
        self.station.sim('fault', operation_id='F')
        missed = self.air_status('fast')
        assert missed == {'program_id': 'P', 'feed': 'fast', 'source_no': 1,
                          'status': 'missed'}
        assert self.station.played('fast', 'P') == []
        # Missed is terminal; new operations cannot air the slot again.
        self.air(409, 'fast', 'retry')

    def test_adjacent_intervals_do_not_overlap(self):
        install_trial(self.station, slow_first=13)
        self.station.sim('tick', tick=10)
        fast = self.air(200, 'fast', 'F')
        assert fast['status'] == 'played'
        self.station.sim('tick', tick=13)
        slow = self.air(200, 'slow', 'S')
        assert (slow['start_tick'], slow['end_tick']) == (13, 16)
        assert [row['start_tick'] for row in self.station.speaker_log()] == [10, 13]

    def test_unrelated_pending_does_not_block(self):
        # Fast window [10,13); the slow trial uses a later, non-colliding window.
        self.station.freeze('P', [3], ['intro'])
        self.station.expect(201, 'POST', '/feeds/fast/programs', {
            'program_id': 'P', 'start_tick': 10, 'delay': 0,
            'shared_air': {'latest_tick': 10}})
        self.station.expect(201, 'POST', '/feeds/slow/programs', {
            'program_id': 'P', 'start_tick': 20, 'delay': 0,
            'shared_air': {'latest_tick': 20}})
        self.station.advance('fast', 10)
        self.station.advance('slow', 20)
        self.station.sim('tick', tick=10)
        self.station.sim('fault', operation_id='F', hide=True)
        self.air(202, 'fast', 'F')
        # The slow window starts at 20; its interval cannot collide with [10,13).
        self.station.sim('tick', tick=20)
        slow = self.air(200, 'slow', 'S')
        assert slow['status'] == 'played'
        assert (slow['start_tick'], slow['end_tick']) == (20, 23)

    def test_trial_installation_rules(self):
        self.station.freeze('multi', [1, 1], ['bed', 'bed'])
        status, body = self.station.request('POST', '/feeds/fast/programs', {
            'program_id': 'multi', 'start_tick': 30, 'delay': 0,
            'shared_air': {'latest_tick': 30}})
        assert status == 409, body
        self.station.freeze('one', [2], ['bed'])
        status, _ = self.station.request('POST', '/feeds/fast/programs', {
            'program_id': 'one', 'start_tick': 30, 'delay': 0,
            'shared_air': {'latest_tick': 29}})
        assert status == 409
        status, _ = self.station.request('POST', '/feeds/fast/programs', {
            'program_id': 'one', 'start_tick': 30, 'delay': 0,
            'shared_air': {'latest_tick': '30'}})
        assert status == 422
        self.station.freeze('plain', [1], ['bed'])
        self.station.install('fast', 'plain', 40)
        status, _ = self.station.request('POST', '/feeds/slow/programs', {
            'program_id': 'plain', 'start_tick': 41, 'delay': 0,
            'shared_air': {'latest_tick': 41}})
        assert status == 409

    def test_ordinary_cuts_and_replay_reject_trial(self):
        install_trial(self.station)
        self.station.cut('C', 'P', 1, status=409)
        self.station.advance('fast', 10)
        replay = self.station.control('replay', 'fast', 'P', 1)
        assert replay == {'status': 'pending', 'new': False}
        assert self.station.played('fast', 'P') == []

    def test_review_pending_lists_the_missing_feed(self):
        install_trial(self.station)
        self.station.sim('tick', tick=10)
        self.station.sim('fault', operation_id='F', hold=True, hide=True)
        self.air(202, 'fast', 'F')
        self.station.sim('tick', tick=13)
        self.air(200, 'slow', 'S')
        partial = self.station.seal('R', 'P')
        assert partial['status'] == 'pending'
        assert partial['missing'] == [{'source_no': 1, 'feed': 'fast'}]


class TestSharedAirOnPlainService(RadioCase):
    def test_shared_air_unknown_without_trial(self):
        self.radio.freeze('A', [1])
        self.radio.install('fast', 'A', 10)
        self.radio.advance('fast', 10)
        assert self.radio.played('fast', 'A')[0]['content'] == 'audio:station-bed'
        status, body = self.radio.request('POST', '/shared-air', {
            'program_id': 'A', 'feed': 'fast', 'operation_id': 'X'})
        assert status == 409, body
        status, _ = self.radio.request('GET', '/shared-air?program_id=A&feed=fast')
        assert status == 404
