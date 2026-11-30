from tests.support import RadioCase, scenario


class TestPlan(RadioCase):
    def test_two_delays(self):
        self.radio.freeze('A', [2, 1], ['intro', 'outro'])
        fast = self.radio.install('fast', 'A', 100, 0)['slots']
        slow = self.radio.install('slow', 'A', 100, 3)['slots']
        starts = [[slot['start_tick'] for slot in slots] for slots in (fast, slow)]
        expected = [[100, 102], [103, 105]]
        self.assertEqual(starts, expected)
        self.assertEqual([[slot['source_no'] for slot in slots] for slots in (fast, slow)], [[1, 2], [1, 2]])
        self.assertEqual([[slot['duration'] for slot in slots] for slots in (fast, slow)], [[2, 1], [2, 1]])
        self.radio.advance('fast', 102)
        actual = [[entry['source_no'], entry['start_tick'], entry['content']]
                  for entry in self.radio.played('fast', 'A')]
        downstream = [[1, 100, 'audio:morning-intro'], [2, 102, 'audio:morning-outro']]
        self.assertEqual(actual, downstream)
        scenario('T1', {'durations': [2, 1], 'start_tick': 100, 'delays': [0, 3]},
                 expected, starts, downstream, actual, ['schedule/slots.py', 'output/play.py'],
                 'Second slot starts exactly two ticks after the first')

    def test_invalid_duration(self):
        previous = self.radio.freeze('good', [1])
        self.radio.freeze('invalid', [1, 0], status=422)
        self.assertIsNone(self.radio.server.radio.programs.load_manifest('invalid'))
        self.radio.install('fast', 'invalid', 10, status=404)
        self.radio.install('fast', 'good', 10)
        self.radio.advance('fast', 10)
        self.assertEqual(self.radio.played('fast', 'good')[0]['content'], previous['sources'][0]['content'])

    def test_overlapping_install(self):
        self.radio.freeze('first', [2, 2])
        self.radio.freeze('second', [2, 2])
        self.radio.install('fast', 'first', 20)
        self.radio.install('fast', 'second', 17, status=409)
        self.radio.advance('fast', 25)
        first = self.radio.played('fast', 'first')
        self.assertEqual([(entry['start_tick'], entry['end_tick']) for entry in first], [(20, 22), (22, 24)])
        self.assertEqual(self.radio.played('fast', 'second'), [])
