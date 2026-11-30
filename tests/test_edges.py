import sqlite3

from tests.support import RadioCase


class TestPlanAndAirEdges(RadioCase):
    def test_source_order_and_invalid_manifest(self):
        manifest = self.radio.freeze('repeat', [1, 3, 2], ['intro', 'bed', 'intro'])
        self.assertEqual([(s['source_no'], s['clip_id'], s['duration']) for s in manifest['sources']],
                         [(1, 'intro', 1), (2, 'bed', 3), (3, 'intro', 2)])
        slots = self.radio.install('slow', 'repeat', 5, 3)['slots']
        self.assertEqual([slot['start_tick'] for slot in slots], [8, 9, 12])
        invalid = [[], [{'clip_id': 'unknown', 'duration': 1}], [{'clip_id': 'bed'}]]
        invalid.extend([{'clip_id': 'bed', 'duration': value}] for value in (-1, True, 1.0, '1', None))
        for index, entries in enumerate(invalid):
            with self.subTest(entries=entries):
                program = f'invalid-{index}'
                self.radio.expect(422, 'POST', '/programs', {'program_id': program, 'segments': entries})
                self.assertIsNone(self.radio.server.radio.programs.load_manifest(program))
                self.radio.install('slow', program, 30, status=404)
        self.radio.advance('slow', 12)
        self.assertEqual([p['content'] for p in self.radio.played('slow', 'repeat')],
                         ['audio:morning-intro', 'audio:station-bed', 'audio:morning-intro'])

    def test_contained_and_adjacent_windows(self):
        self.radio.freeze('inner', [2])
        self.radio.freeze('outer', [4])
        self.radio.freeze('before', [1])
        self.radio.freeze('after', [2])
        self.radio.install('fast', 'inner', 20)
        self.radio.install('fast', 'outer', 19, status=409)
        self.radio.install('fast', 'before', 19)
        self.radio.install('fast', 'after', 22)
        actual = self.radio.advance('fast', 24)['played']
        self.assertEqual([(p['program_id'], p['start_tick'], p['end_tick']) for p in actual],
                         [('before', 19, 20), ('inner', 20, 22), ('after', 22, 24)])
        self.assertEqual(self.radio.played('fast', 'outer'), [])

    def test_history_scope_and_pending_barrier(self):
        self.radio.freeze('A', [2, 1])
        self.radio.freeze('B', [1], ['intro'])
        self.radio.install('fast', 'A', 10)
        self.radio.install('slow', 'A', 13)
        self.radio.install('slow', 'B', 8)
        self.radio.control('withhold_fact', 'fast', 'A', 1)
        self.assertEqual(self.radio.cut('C1', 'A', 1)['status'], 'pending')
        result = self.radio.advance('slow', 16)
        self.assertEqual((result['status'], result['tick']), ('pending', 12))
        self.assertEqual([(p['program_id'], p['source_no']) for p in result['played']], [('B', 1)])
        self.assertEqual(self.radio.played('slow', 'A'), [])
        self.assertEqual(self.radio.played('fast', 'B'), [])
        self.assertEqual(self.radio.played('slow', 'B'), result['played'])
        self.radio.played('other', 'B', status=404)
        self.radio.played('slow', 'missing', status=404)
        self.radio.advance('other', 16, status=404)
        self.radio.cut('bad', 'A', 3, status=404)
        self.radio.cut_status('bad', status=404)
        self.radio.control('release', 'fast', 'A', 1)
        self.assertEqual(self.radio.cut_status('C1')['status'], 'success')
        self.radio.advance('slow', 16)
        self.assertEqual([(p['source_no'], p['kind']) for p in self.radio.played('slow', 'A')],
                         [(1, 'silence'), (2, 'original')])

    def test_initialize_preserves_user_values_and_results(self):
        self.radio.freeze('A', [1, 2])
        for feed, delay in (('fast', 0), ('slow', 3)):
            self.radio.install(feed, 'A', 10, delay)
        cut = self.radio.cut('quiet', 'A', 2)
        self.assertEqual(cut['status'], 'success')
        plays = {feed: self.radio.advance(feed, tick)['played']
                 for feed, tick in (('fast', 11), ('slow', 14))}
        self.assertEqual([entry['content'] for entry in plays['fast']], ['audio:station-bed', 'silence:2'])
        report = self.radio.seal('saved', 'A')
        with sqlite3.connect(self.data / 'desk.sqlite3') as connection:
            connection.execute('UPDATE approved_clips SET origin = ?, content = ? WHERE clip_id = ?',
                               ('班中维护#1', 'audio:maintained-bed', 'bed'))
            connection.execute('DELETE FROM approved_clips WHERE clip_id = ?', ('outro',))
        self.radio.restart()
        self.radio.restart()
        new = self.radio.freeze('B', [1, 1], ['bed', 'outro'])['sources']
        self.assertEqual((new[0]['origin'], new[0]['content']), ('班中维护#1', 'audio:maintained-bed'))
        self.assertEqual(new[1]['content'], 'audio:morning-outro')
        self.assertEqual(self.radio.cut_status('quiet'), cut)
        self.assertEqual(self.radio.report('saved'), report)
        for feed, tick in (('fast', 11), ('slow', 14)):
            self.assertEqual(self.radio.played(feed, 'A'), plays[feed])
            self.assertEqual(self.radio.advance(feed, tick)['played'], [])
            self.radio.advance(feed, tick - 1, status=409)
        self.radio.install('fast', 'B', 20)
        self.radio.advance('fast', 21)
        self.assertEqual(self.radio.played('fast', 'B')[0]['content'], 'audio:maintained-bed')

    def test_cut_waits_for_missing_installation(self):
        self.radio.freeze('A', [1])
        self.radio.install('fast', 'A', 10)
        self.assertEqual(self.radio.cut('early', 'A', 1)['status'], 'pending')
        self.radio.install('slow', 'A', 13)
        self.assertEqual(self.radio.advance('slow', 13)['status'], 'pending')
        self.assertEqual(self.radio.cut_status('early')['status'], 'success')
        self.assertEqual(self.radio.advance('slow', 13)['played'][0]['content'], 'silence:1')
        self.assertEqual(self.radio.cut('later', 'A', 1)['status'], 'too_late')
        self.assertEqual(self.radio.advance('fast', 10)['played'][0]['content'], 'silence:1')
