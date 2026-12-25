"""Barline detection for paired GP5 Bravura staff and TAB exports."""
from collections import Counter
from pathlib import Path
import unittest

from backend.pdf_engine import analyze_pdf, convert_pdf, gp5_parser
from backend.score_model import duration_to_quarters


class GP5BarlineTests(unittest.TestCase):
    def test_full_height_stems_in_both_directions(self):
        # The first stem starts a little above the top rule, the second
        # finishes below the bottom rule. Only x=180 is a true barline.
        lines = [[20, y, 340, y, .3] for y in (100, 106, 112, 118, 124, 148, 157, 166, 175)]
        lines.extend([[100, 98.2, 100, 122.8, .7], [260, 101.2, 260, 125.8, .7],
                      [180, 100, 180, 124, .9]])
        chars = [dict(x=93.4, y=124, cp=0xE0A4, sz=24, f='GPBravuraRegular'),
                 dict(x=260, y=100, cp=0xE0A4, sz=24, f='GPBravuraRegular')]
        for x in (96.7, 263.3):
            chars.append(dict(x=x-2, x1=x+2, y=151, cp=48, sz=10, f='Arial'))
        page = dict(lines=lines, chars=chars)
        rows = gp5_parser.parse_bars({'pages': [page]}, [[]])
        self.assertEqual([r['x'] for r in rows], [[20, 180], [180, 340]])
        self.assertEqual([r['ev'][0]['stem'][0] for r in rows], [100, 260])
        self.assertEqual([len(r['tn']) for r in rows], [1, 1])

        # A separately drawn TAB barline still counts at the same x.
        lines.append([100, 148, 100, 175, .9])
        rows = gp5_parser.parse_bars({'pages': [page]}, [[]])
        self.assertEqual([r['x'] for r in rows], [[20, 100], [100, 180], [180, 340]])

    def test_watermarked_west_lake_gp5_export(self):
        pdf = Path.home() / 'Desktop' / '贝斯谱' / '西湖+痛仰.pdf'
        if not pdf.is_file():
            self.skipTest('Local GP5 PDF sample is not installed')
        analysis = analyze_pdf(pdf)
        self.assertEqual((analysis['dialect'], analysis['bars']), ('gp5', 96))
        score, report = convert_pdf(pdf)
        self.assertEqual((report['bars'], report['notes']), (96, 425))
        self.assertEqual(Counter(d['page'] for d in report['barDiagnostics']),
                         {1: 28, 2: 32, 3: 32, 4: 4})
        self.assertEqual(report['tempos'], {'1': 90, '65': 180, '81': 90})
        self.assertEqual(report['rhythmRepairs'], [])
        self.assertEqual(report['verification']['mismatches'], 0)
        self.assertEqual(report['verification']['notes'], 479)
        for number in (43, 47):
            beats = score['tracks'][0]['measures'][number-1]['beats']
            self.assertEqual(len(beats), 8)
            self.assertEqual(sum(duration_to_quarters(b['duration']) for b in beats), 4)
            self.assertTrue(beats[3]['isRest'])
