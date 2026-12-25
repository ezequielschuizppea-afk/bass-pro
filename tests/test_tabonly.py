"""GP7 TAB-only regressions. The optional real PDF stays outside the repo."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import fitz

from backend.gtp_io import read_gtp
from backend.pdf_engine import analyze_pdf, convert_pdf, gp7_parser
from backend.pdf_engine.extract import extract
from backend.pdf_engine.geometry import text, text_runs
from backend.score_model import duration_to_quarters


SAMPLE = Path.home() / 'Desktop' / '贝斯谱' / '玫瑰传说 - 副本.pdf'


class TabOnlyTests(unittest.TestCase):
    def test_tuning_labels(self):
        for s in ('Drop D', 'DROPPED D', 'Drop-D', '④ = D', '4=D', '(4) = D'):
            self.assertTrue(gp7_parser._drop_d(s, 4), s)
        self.assertTrue(gp7_parser._drop_d('⑥ = D', 6))
        for s in ('⑥ = D', 'Dropped C', 'Drop D#', 'Drop Db', '1 = D', '4/4 = D'):
            self.assertFalse(gp7_parser._drop_d(s, 4), s)

    def test_bare_beams_meter_and_tuning(self):
        # Repeated open-string strokes separated by less than the ordinary
        # digit-grouping threshold. Each has a separate stem below the TAB.
        with TemporaryDirectory(dir=Path(__file__).parent) as folder:
            path = Path(folder)/'tab.pdf'
            with fitz.open() as doc:
                page = doc.new_page(width=340, height=250)
                for y in (120, 129, 138, 147):
                    page.draw_line((20,y), (320,y), width=.3)
                page.draw_line((165,120), (165,147), width=.8)
                page.insert_text((26,54), 'Dropped D', fontsize=10)
                page.insert_text((26,69), 'q = 80', fontsize=10)
                page.insert_text((26,85), '1/4', fontsize=10)
                page.insert_text((179,85), '4/4', fontsize=10)
                for x in (65, 72, 79, 86):
                    page.insert_text((x-2.78,150.4), '0', fontsize=10)
                    page.draw_line((x,153), (x,169), width=.65)
                for y in (162, 166):
                    page.draw_rect((65,y,86,y+3), color=None, fill=(0,))
                doc.save(path)
            info = analyze_pdf(path)
            self.assertEqual((info['dialect'], info['notes'], info['tempo']), ('gp7', 4, 80))
            self.assertEqual(info['tuning'], [43,38,33,26])
            score, report = convert_pdf(path)
            self.assertEqual([m['timeSignature'] for m in score['measures']],
                             [{'num':1,'den':4}, {'num':4,'den':4}])
            self.assertEqual(report['rhythmRepairs'], [])
            self.assertEqual(report['verification']['mismatches'], 0)
            first, second = score['tracks'][0]['measures']
            self.assertEqual([duration_to_quarters(b['duration']) for b in first['beats']], [.25]*4)
            self.assertEqual([b['notes'][0]['midi'] for b in first['beats']], [26]*4)
            self.assertTrue(all(b['isRest'] for b in second['beats']))
            override, _ = convert_pdf(path, {'presetKey':'bass_4_std', 'tempo':100})
            self.assertEqual(override['tracks'][0]['tuning'], [43,38,33,28])
            self.assertEqual(override['meta']['tempo'], 100)

    @unittest.skipUnless(SAMPLE.is_file(), 'Optional GP7 TAB-only sample unavailable')
    def test_dropped_d_printed_measures_and_source_agreement(self):
        data, paths = extract(SAMPLE)
        rows = gp7_parser.parse_bars(data, paths)
        self.assertEqual([r['printed'] for r in rows], list(range(1,90)))
        # The circled 4 is a vector path. Check it independently of the text.
        runs = text_runs(data['pages'][0]['chars'])
        tuning_line = {'chars': next(run for run in runs if text(run) == '= D')}
        self.assertTrue(gp7_parser._has_drop_d(tuning_line, paths[0], rows[0]))
        self.assertFalse(gp7_parser._has_drop_d(tuning_line, [], rows[0]))
        score, report = convert_pdf(SAMPLE)
        self.assertEqual((report['bars'], report['notes'], report['tempo']), (89,769,80))
        self.assertEqual(report['tuning'], [43,38,33,26])
        self.assertEqual(report['rhythmRepairs'], [])
        self.assertFalse(any(d['inferred'] for d in report['barDiagnostics']))
        self.assertEqual(report['verification']['mismatches'], 0)
        self.assertEqual(report['verification']['notes'], 770)
        meters = [m['timeSignature'] for m in score['measures']]
        changes = [(i+1, t['num'], t['den']) for i,t in enumerate(meters) if i==0 or t!=meters[i-1]]
        self.assertEqual(changes, [(1,4,4),(8,1,4),(21,4,4),(69,2,4),(70,4,4)])

        # The matching GP is an independent check of every beat, including
        # rests, dotted rhythms, the hidden tied fret and both slide chains.
        source = SAMPLE.with_suffix('.gp')
        if source.is_file():
            original = read_gtp(source.read_bytes(), filename=source.name)

            def measures(s):
                for m in s['tracks'][0]['measures']:
                    yield [(duration_to_quarters(b['duration']), [
                        (n['string'], n['fret'], n['midi'], n.get('type','normal'),
                         n.get('effect',{}).get('slide')) for n in b['notes']])
                           for b in m['beats']]

            self.assertEqual(list(measures(score)), list(measures(original)))


if __name__ == '__main__':
    unittest.main()
