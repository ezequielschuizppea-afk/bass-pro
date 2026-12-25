"""Read-only Mutopia acceptance checks plus portable glyph/geometry tests."""
from collections import Counter
from pathlib import Path
import unittest

from backend.jianpu import track_to_jianpu_text
from backend.pdf_engine import analyze_pdf, convert_pdf, staff_parser
from backend.pdf_engine.converter import _dialect
from backend.pdf_engine.extract import extract
from backend.pdf_engine.geometry import all_systems
from backend.score_model import duration_to_quarters


WEB = Path(__file__).resolve().parents[1] / '.runtime' / 'web_pdf_samples'


def glyph(name, x, y):
    return dict(name=name, x=x, y=y, size=20, width=6)


def staff(*music):
    return dict(lines=[[12,y,280,y,.4] for y in (90,95,100,105,110)],
                width=300, chars=[], music=list(music), rects=[])


class StaffGlyphTests(unittest.TestCase):
    def test_rules_without_fret_text_never_select_gp7(self):
        page = staff()
        page['lines'] += [[12,y,280,y,.4] for y in range(135,176,8)]
        self.assertTrue(all_systems(page)[0]['tab'])
        self.assertEqual(_dialect(dict(pages=[page], has_images=False)), 'staff')

    def test_emmentaler_grid_and_c_clefs(self):
        for clef, name, y in [('alto','C',100), ('tenor','C',95),
                              ('treble','G',105), ('bass','F',95)]:
            page = staff(glyph('clefs.'+name,22,y), glyph('noteheads.s0',52,y))
            # A long beam aligned to a sixth rule must not create a TAB.
            page['lines'].append([20,115,87,115,.4])
            data = dict(pages=[page], has_images=False, meta={})
            self.assertEqual(_dialect(data), 'staff')
            score, report = staff_parser.parse(data, [[]])
            track = score['tracks'][0]
            self.assertEqual(track['clef'], clef)
            self.assertEqual(report['notes'], 1)
            self.assertEqual(track['measures'][0]['beats'][0]['notes'][0]['midi'],
                             {'alto':60,'tenor':60,'bass':53,'treble':67}[clef])

    def test_fingering_numbers_do_not_override_a_staff_clef(self):
        page = staff(glyph('clefs.G',22,105), glyph('noteheads.s1',110,95))
        page['chars'] = [dict(x=x, y=97, cp=49, sz=6, f='Roman') for x in (65,150)]
        self.assertEqual(_dialect(dict(pages=[page],has_images=False)), 'staff')

    def test_flags_dots_rest_and_natural(self):
        page = staff(glyph('clefs.G',15,105), glyph('accidentals.sharp',33,90),
                     glyph('three',42,100), glyph('four',42,110),
                     glyph('noteheads.s2',70,90), glyph('flags.d3',70.5,107),
                     glyph('dots.dot',77,87.5), glyph('rests.4',108,100),
                     glyph('accidentals.natural',140,90), glyph('noteheads.s1',148,90))
        page['rects'].append([70.35,91,70.65,107,True])
        data = dict(pages=[page], has_images=False, meta={})
        score, report = staff_parser.parse(data, [[]])
        beats = score['tracks'][0]['measures'][0]['beats']
        self.assertEqual(report['meter'], {'num':3,'den':4})
        self.assertEqual(report['key'], 'GMajor')
        self.assertFalse(report['rhythmRepairs'])
        self.assertEqual([duration_to_quarters(b['duration']) for b in beats], [.75,.25,2])
        self.assertEqual([[n['midi'] for n in b['notes']] for b in beats], [[78],[],[77]])


class MutopiaTests(unittest.TestCase):
    def read(self, filename, bars, notes, meter, key, clefs):
        path = WEB / filename
        if not path.exists():
            self.skipTest('Optional read-only sample missing: '+filename)
        info = analyze_pdf(path)
        self.assertEqual(info['dialect'], 'staff')
        self.assertEqual((info['bars'], info['notes']), (bars,notes))
        data, _ = extract(path)
        names = Counter(g['name'] for p in data['pages'] for g in p['music'])
        self.assertEqual(sum(n for name,n in names.items() if name.startswith('noteheads.')), notes)
        self.assertFalse(any(s['tab'] for p in data['pages'] for s in all_systems(p)))
        score, report = convert_pdf(path)
        self.assertEqual(report['key'], key)
        self.assertEqual(report['meter'], dict(num=meter[0], den=meter[1]))
        self.assertEqual(report['verification']['mismatches'], 0, report['verification'])
        self.assertEqual(report['verification']['notes'], notes)
        self.assertEqual([t['clef'] for t in score['tracks']], clefs)
        for i,track in enumerate(score['tracks']):
            self.assertTrue(track_to_jianpu_text(score,i).strip())
            self.assertEqual(len(track['measures']),bars)
            for measure in track['measures']:
                for beat in measure['beats']:
                    self.assertEqual(len({n['string'] for n in beat['notes']}), len(beat['notes']))
                    for n in beat['notes']:
                        self.assertEqual(track['tuning'][n['string']-1]+n['fret'], n['midi'])
        return score, report

    def test_cello_with_pickups_and_movement_changes(self):
        score, report = self.read('mutopia_cello_0_bwv1008-a4.pdf',277,2272,(3,4),'FMajor',['bass'])
        track = score['tracks'][0]
        self.assertEqual(track['instrument'],42)
        first = track['measures'][0]['beats']
        self.assertEqual(first[0]['notes'][0]['midi'],50)
        self.assertEqual([duration_to_quarters(b['duration']) for b in first], [.5,.5,1,.25,.25,.25,.25])
        self.assertEqual(score['measures'][63]['timeSignature'],dict(num=4,den=4))
        self.assertTrue(score['measures'][63]['repeatOpen'])
        self.assertEqual(report['sections']['64'],'Allemande')
        self.assertEqual(first[3]['notes'][0]['type'], 'tie')
        self.assertEqual(score['measures'][175]['keySignature'],'DMajor')
        self.assertEqual(score['measures'][199]['timeSignature'],dict(num=3,den=8))
        self.assertIn(64,report['unresolvedBars'])

    def test_octave_treble_and_parallel_onsets(self):
        score, report = self.read('mutopia_guitar_0_aguado-op03n01-a4.pdf',48,326,(3,8),'CMajor',['treble_8vb'])
        self.assertEqual(score['measures'][16]['keySignature'],'FMajor')
        beats = score['tracks'][0]['measures'][1]['beats']
        self.assertEqual([duration_to_quarters(b['duration']) for b in beats], [.5,.25,.25,.5])
        self.assertEqual(report['unresolvedBars'],[8])

    def test_double_graces_and_key_cancellation(self):
        score, report = self.read('mutopia_guitar_1_aguado-op03n02-a4.pdf',56,321,(3,8),'CMajor',['treble_8vb'])
        self.assertEqual([score['measures'][k-1]['keySignature'] for k in (15,21,37,51)],
                         ['CMajor','AMajor','CMajor','CMajor'])
        self.assertEqual([g['bar'] for g in report['verification']['graceFallbacks']], [4,15,40,51])

    def test_vocalise_connected_staves_and_ledger_lines(self):
        score, report = self.read('mutopia_piano_0_Vocalise1-a4.pdf',16,183,(4,4),'CMajor',
                                  ['treble','bass','treble','bass'])
        self.assertEqual(report['rhythmRepairs'], [])
        self.assertEqual([t['instrument'] for t in score['tracks'][2:]], [0,0])
        self.assertEqual([sum(len(b['notes']) for m in t['measures'] for b in m['beats'])
                          for t in score['tracks']], [33,33,86,31])
