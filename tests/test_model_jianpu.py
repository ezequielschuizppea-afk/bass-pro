"""Model, fingering and movable-Do regression tests."""
import unittest

from backend.jianpu import (jianpu_to_midi, midi_to_jianpu, parse_jianpu_text,
                            track_to_jianpu_text)
from backend.score_model import (KEY_SIGNATURES, TUNING_PRESETS, auto_fingering_sequence,
                                 create_demo_score, create_empty_score, duration_to_quarters,
                                 meter_quarters, refinger_track, rest_beats, split_duration, transpose_score)


def events(score):
    return [[(round(duration_to_quarters(b['duration']), 8),
              sorted((n['midi'], n['type']) for n in b['notes']), b.get('lyrics'))
             for b in m['beats']] for m in score['tracks'][0]['measures']]


class FingeringTests(unittest.TestCase):
    def test_presets_and_full_chord_assignment(self):
        for key, tuning in [('bass_4_std', [43, 38, 33, 28]),
                            ('bass_5_std', [43, 38, 33, 28, 23]),
                            ('bass_6_std', [48, 43, 38, 33, 28, 23]),
                            ('guitar_6_std', [64, 59, 55, 50, 45, 40]),
                            ('guitar_7_std', [64, 59, 55, 50, 45, 40, 35]),
                            ('guitar_8_std', [64, 59, 55, 50, 45, 40, 35, 30]),
                            ('ukulele_4_std', [69, 64, 60, 67]),
                            ('banjo_5_std', [62, 59, 55, 50, 67])]:
            with self.subTest(key=key):
                self.assertEqual(TUNING_PRESETS[key]['tuning'], tuning)
                pitches = [p + 2 for p in reversed(tuning)]
                result = auto_fingering_sequence([pitches, []], tuning)
                self.assertEqual(result[1], [])
                self.assertEqual({s for s, _ in result[0]}, set(range(1, len(tuning)+1)))
                self.assertEqual([tuning[s-1] + f for s, f in result[0]], pitches)

    def test_capo_modulation_and_chord_transposition(self):
        score = create_demo_score()
        tr = score['tracks'][0]
        tr['capo'] = 2
        for m in tr['measures']:
            for beat in m['beats']:
                for n in beat['notes']:
                    n['midi'] += 2
        tr['measures'][0]['beats'][0]['chord'] = 'G/B'
        score['measures'][2]['keySignature'] = 'CMajor'
        moved = transpose_score(score, 2)
        self.assertEqual(moved['meta']['keySignature'], 'AMajor')
        self.assertEqual(moved['measures'][2]['keySignature'], 'DMajor')
        self.assertEqual(moved['tracks'][0]['measures'][0]['beats'][0]['chord'], 'A/C#')
        self.assertEqual(score['tracks'][0]['measures'][0]['beats'][0]['chord'], 'G/B')
        self.assertEqual(moved['tracks'][2], score['tracks'][2])
        retuned = refinger_track(moved['tracks'][0], [43, 38, 33, 26])
        for measure in retuned['measures']:
            for b in measure['beats']:
                for n in b['notes']:
                    self.assertEqual(n['midi'], retuned['tuning'][n['string']-1] + 2 + n['fret'])

    def test_full_bar_rests_and_unique_ids(self):
        for num, den in [(2, 4), (3, 4), (5, 4), (6, 8), (7, 8), (9, 8), (12, 8)]:
            ts = {'num': num, 'den': den}
            self.assertEqual(sum(duration_to_quarters(b['duration']) for b in rest_beats(ts)), meter_quarters(ts))
        s = create_demo_score()
        ids = [b['id'] for t in s['tracks'] for m in t['measures'] for b in m['beats']]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(create_empty_score(preset_key='drums')['tracks'][0]['channel'], 9)
        self.assertEqual(create_empty_score(preset_key='piano')['tracks'][0]['tuning'], [])

    def test_empty_score_rejects_invalid_inputs(self):
        for options in ({'bars': 0}, {'time_sig': (2, 0)}, {'key_sig': 'Z'}, {'tempo': -1}):
            with self.assertRaises(ValueError):
                create_empty_score(**options)

    def test_midi_grid_never_loses_subdivisions(self):
        for n in range(1, 193):
            parts = split_duration(n / 48)
            self.assertAlmostEqual(sum(duration_to_quarters(d) for d in parts), n / 48)


class JianpuTests(unittest.TestCase):
    def test_all_pitches_in_all_keys(self):
        for key in KEY_SIGNATURES:
            for pitch in range(128):
                j = midi_to_jianpu(pitch, key, 3)
                self.assertEqual(jianpu_to_midi(j['degree'], j['accidental'], j['octave'], key, 3), pitch)
        self.assertEqual(midi_to_jianpu(66, 'F')['accidental'], 'b')
        self.assertEqual(midi_to_jianpu(61, 'C')['accidental'], '#')

    def test_unicode_header_inline_rhythm_and_markers(self):
        s = parse_jianpu_text("# 测试 - 作者\n1=B♭ 3/4 ♩=86 | [A] ♭3, ♯1' _0. __0 | 1=G m=6/8 q=96 0 - - |",
                              preset_key='piano')
        self.assertEqual(s['meta']['keySignature'], 'BMajorFlat')
        self.assertEqual(s['meta']['tempo'], 86)
        self.assertEqual(s['measures'][0]['marker']['title'], 'A')
        self.assertEqual(s['measures'][1]['timeSignature'], {'num': 6, 'den': 8})
        self.assertEqual(s['measures'][1]['tempo'], 96)
        self.assertEqual([x[0] for x in events(s)[0]], [1, 1, .75, .25])
        self.assertEqual([x[1][0][0] for x in events(s)[0][:2]], [61, 83])
        parsed = parse_jianpu_text(track_to_jianpu_text(s), preset_key='piano')
        self.assertEqual(events(s), events(parsed))
        self.assertEqual(s['measures'], parsed['measures'])

    def test_ties_chord_octave_and_lyrics(self):
        s = parse_jianpu_text("| [1,3,5] {测 试} (1~ 3 5~) | (1, 3 5) - - | - |",
                              preset_key='guitar_6_std')
        self.assertEqual(events(s)[0][0][1], [(48, 'normal'), (52, 'normal'), (55, 'normal')])
        self.assertEqual([t for _, t in events(s)[0][1][1]], ['tie', 'normal', 'tie'])
        self.assertEqual(events(s)[1][0][1][0][0], 36)
        self.assertTrue(all(t == 'tie' for _, t in events(s)[2][0][1]))
        parsed = parse_jianpu_text(track_to_jianpu_text(s, target_key='Db'), preset_key='guitar_6_std')
        self.assertEqual(events(s), events(parsed))

    def test_single_shorthand_and_comma_spacing(self):
        self.assertEqual(events(parse_jianpu_text('1/2'))[0][0][0], .5)
        self.assertEqual(events(parse_jianpu_text('1=G 4/4 ♩=86 (1, 3, 5)')),
                         events(parse_jianpu_text('1=G | [1,3,5] |')))

    def test_tuplet_and_duration_shorthands(self):
        s = parse_jianpu_text('| 1/2 1/4 1*2 | _1@3:2 _1@3:2 _1@3:2 | 0*4. 0.. |')
        self.assertEqual([x[0] for x in events(s)[0]], [.5, .25, 2])
        self.assertAlmostEqual(sum(x[0] for x in events(s)[1]), 1)
        self.assertEqual([x[0] for x in events(s)[2]], [6, 1.75])
        self.assertEqual(events(parse_jianpu_text(track_to_jianpu_text(s))), events(s))

    def test_invalid_input_is_actionable(self):
        for text in ('1=C 4/4', '| ♯9 |', '1=C 3/0 | 1 |', '| (1 3 |', '| _0@3:0 |'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_jianpu_text(text)
