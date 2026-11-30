from http.client import RemoteDisconnected

from tests.support import RadioCase, scenario


class TestAir(RadioCase):
    def test_normal_play(self):
        self.radio.freeze('A', [2, 1], ['intro', 'outro'])
        for feed, start in (('fast', 10), ('slow', 13)):
            self.radio.install(feed, 'A', start)
            result = self.radio.advance(feed, start + 2)
            self.assertEqual(result['status'], 'advanced')
            played = self.radio.played(feed, 'A')
            self.assertEqual(result['played'], played)
            self.assertEqual([(p['sequence'], p['source_no'], p['kind'], p['duration']) for p in played],
                             [(1, 1, 'original', 2), (2, 2, 'original', 1)])
            replay = self.radio.advance(feed, start + 2)
            self.assertEqual(replay, {'status': 'advanced', 'tick': start + 2, 'played': []})
            old_action = self.radio.control('replay', feed, 'A', 1)
            self.assertFalse(old_action['new'])
            self.assertEqual(old_action['receipt'], played[0])
            self.assertEqual(self.radio.played(feed, 'A'), played)
            self.radio.advance(feed, start + 1, status=409)

    def test_cut_before_play(self):
        self.radio.load_shift()
        self.radio.freeze('B', [1])
        self.radio.install('slow', 'B', 84)
        self.radio.advance('fast', 141)
        self.radio.control('hold_action', 'fast', 'A', 42)
        waiting = self.radio.advance('fast', 142)
        self.assertEqual(waiting, {'status': 'pending', 'tick': 141, 'played': []})
        self.radio.control('withhold_fact', 'fast', 'A', 42)
        self.assertEqual(self.radio.cut('C42', 'A', 42)['status'], 'pending')
        slow_prefix = self.radio.advance('slow', 145)
        self.assertEqual((slow_prefix['status'], slow_prefix['tick']), ('pending', 144))
        self.assertEqual([entry['kind'] for entry in self.radio.played('slow', 'B')], ['original'])
        self.assertEqual(len(self.radio.played('slow', 'A')), 41)
        self.radio.control('release', 'fast', 'A', 42)
        cut = self.radio.cut_status('C42')
        self.assertEqual(cut['status'], 'success')
        first = self.radio.control('replay', 'fast', 'A', 42)
        self.assertTrue(first['new'])
        replay = self.radio.control('replay', 'fast', 'A', 42)
        self.assertFalse(replay['new'])
        self.assertEqual(replay['receipt'], first['receipt'])
        self.radio.advance('fast', 145)
        self.radio.advance('slow', 148)
        self.assertEqual(self.radio.cut('C42', 'A', 42), cut)
        actual = {}
        for feed in ('fast', 'slow'):
            played = self.radio.played(feed, 'A')
            self.assertEqual([p['source_no'] for p in played], list(range(1, 44)))
            actual[feed] = [[p['source_no'], p['start_tick'], p['duration'], p['kind'], p['content']]
                            for p in played[40:]]
        expected = {
            'fast': [[41, 140, 2, 'original', 'audio:morning-intro'], [42, 142, 3, 'silence', 'silence:3'],
                     [43, 145, 1, 'original', 'audio:morning-outro']],
            'slow': [[41, 143, 2, 'original', 'audio:morning-intro'], [42, 145, 3, 'silence', 'silence:3'],
                     [43, 148, 1, 'original', 'audio:morning-outro']],
        }
        self.assertEqual(actual, expected)
        scenario('T5', {'program_id': 'A', 'source_no': 42, 'delays': [0, 3], 'held_tick': 142},
                 'success', cut['status'], expected, actual,
                 ['schedule/queue.py', 'output/eligibility.py', 'output/play.py', 'edit/coordination.py'],
                 'Manual 41–43 slot windows and the original three-beat target replaced with silence')

    def test_lost_original_result(self):
        self.radio.load_shift()
        self.radio.advance('fast', 141)
        self.radio.advance('slow', 144)
        self.radio.control('lose_reply', 'fast', 'A', 42)
        with self.assertRaises(RemoteDisconnected):
            self.radio.advance('fast', 142)
        first = self.radio.played('fast', 'A')
        self.assertEqual((len(first), first[-1]['source_no'], first[-1]['kind']), (42, 42, 'original'))
        pending = self.radio.cut('late', 'A', 42)['status']
        self.assertEqual(pending, 'pending')
        self.assertEqual(self.radio.cut_status('late')['status'], 'pending')
        self.assertEqual(self.radio.advance('slow', 145), {'status': 'pending', 'tick': 144, 'played': []})
        self.radio.control('release', 'fast', 'A', 42)
        final = self.radio.cut_status('late')['status']
        self.assertEqual(final, 'too_late')
        self.radio.advance('slow', 145)
        self.assertEqual(self.radio.played('fast', 'A'), first)
        actual = [self.radio.played(feed, 'A')[-1]['content'] for feed in ('fast', 'slow')]
        expected = ['audio:street-interview', 'audio:street-interview']
        self.assertEqual(actual, expected)
        scenario('T6', {'source_no': 42, 'fast_commit_tick': 142, 'slow_start': 145},
                 ['pending', 'too_late'], [pending, final], expected, actual,
                 ['output/receipts.py', 'output/eligibility.py', 'edit/coordination.py', 'edit/decision.py'],
                 'The committed original at tick 142 precedes the request; both target records stay original')

    def test_reopen_and_replay(self):
        self.radio.load_shift()
        self.radio.advance('fast', 141)
        self.radio.control('hold_action', 'fast', 'A', 42)
        self.assertEqual(self.radio.advance('fast', 142)['status'], 'pending')
        self.radio.control('withhold_fact', 'slow', 'A', 42)
        order = self.radio.cut('overnight', 'A', 42)
        self.assertEqual(order['status'], 'pending')
        self.radio.restart()
        self.assertEqual(self.radio.cut_status('overnight'), order)
        self.radio.cut('overnight', 'A', 41, status=409)
        self.assertEqual(self.radio.cut('overnight', 'A', 42), order)
        self.radio.control('release', 'slow', 'A', 42)
        final = self.radio.cut('overnight', 'A', 42)
        self.assertEqual(final['status'], 'success')
        self.assertEqual(self.radio.control('replay', 'fast', 'A', 42)['status'], 'pending')
        self.radio.control('release', 'fast', 'A', 42)
        aired = self.radio.control('replay', 'fast', 'A', 42)
        self.assertTrue(aired['new'])
        self.assertEqual((aired['receipt']['kind'], aired['receipt']['duration']), ('silence', 3))
        self.radio.advance('slow', 145)
        self.radio.restart()
        self.assertEqual(self.radio.cut_status('overnight'), final)
        old = self.radio.control('replay', 'fast', 'A', 42)
        self.assertFalse(old['new'])
        self.assertEqual(old['receipt'], aired['receipt'])
        for feed in ('fast', 'slow'):
            played = self.radio.played(feed, 'A')
            self.assertEqual([p['source_no'] for p in played], list(range(1, 43)))
            self.assertEqual(played[-1]['content'], 'silence:3')
