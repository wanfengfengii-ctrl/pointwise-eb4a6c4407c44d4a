from tests.support import RadioCase, scenario


class TestReview(RadioCase):
    def test_seal_after_both_feeds(self):
        self.radio.freeze('A', [2, 1], ['intro', 'outro'])
        self.radio.install('fast', 'A', 10)
        self.radio.install('slow', 'A', 10, 3)
        cut = self.radio.cut('last-line', 'A', 2)
        self.assertEqual(cut['status'], 'success')
        self.radio.advance('fast', 12)
        self.radio.advance('slow', 13)
        waiting = self.radio.seal('shift', 'A')
        self.assertEqual(waiting, {'report_id': 'shift', 'program_id': 'A', 'status': 'pending',
                                   'missing': [{'source_no': 2, 'feed': 'slow'}]})
        self.radio.report('shift', status=404)
        self.radio.advance('slow', 15)
        report = self.radio.seal('shift', 'A')
        self.assertEqual(report['status'], 'sealed')
        self.assertEqual(report['rows'][1]['cuts'], [cut])
        actual = [[row['source']['source_no'], row['source']['origin'], row['comparison'],
                   row['actual']['fast']['start_tick'], row['actual']['slow']['start_tick']]
                  for row in report['rows']]
        expected = [[1, '柳桥早间节目/导语#2', 'both_original', 10, 13],
                    [2, '柳桥早间节目/片尾#1', 'both_silence', 12, 15]]
        self.assertEqual(actual, expected)
        for feed in ('fast', 'slow'):
            self.assertEqual([row['actual'][feed] for row in report['rows']], self.radio.played(feed, 'A'))
        self.radio.restart()
        self.assertEqual(self.radio.report('shift'), report)
        self.assertEqual(self.radio.seal('shift', 'A'), report)
        scenario('T8', {'program_id': 'A', 'durations': [2, 1], 'cut_source': 2, 'slow_first_target': 13},
                 [{'source_no': 2, 'feed': 'slow'}], waiting['missing'], expected, actual,
                 ['review/coverage.py', 'review/compare.py', 'review/seal.py', 'review/reports.py'],
                 'At slow tick 13 only its first slot can have aired; compare both fixed slots after tick 15')
