"""End-to-end PDF regression fixtures. Each test uses a single pitch, rest
or isolated chord. The source PDFs are generated locally and never installed.
"""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import fitz

from backend.pdf_engine import analyze_pdf, convert_pdf, render_page_png
from backend.pdf_engine import gp5_parser, rhythm
from backend.score_model import duration_to_quarters, meter_quarters, TUNING_PRESETS


def system(p, top=100, step=6, strings=6, xs=(24,380)):
    for line in range(5):
        y = top+step*line
        p.draw_line((xs[0],y),(xs[-1],y),width=step*.05)
    for x in xs:
        p.draw_line((x,top),(x,top+step*4),width=.6)
    for line in range(strings):
        y = top + step*(8+line*1.5)
        p.draw_line((xs[0],y),(xs[-1],y),width=step*.05)


def head(page, x, y, step=6):
    page.draw_oval((x-.59*step,y-.5*step,x+.59*step,y+.5*step),color=None,fill=(0,))


def fret(page, x, string=1, value=0, top=100, step=6):
    text = str(value)
    y = top + step*(8+(string-1)*1.5)
    offset = fitz.get_text_length(text,fontsize=step*1.6)/2
    page.insert_text((x-offset,y+.54*step),text,fontsize=step*1.6)


def duration(bar):
    return sum(duration_to_quarters(b['duration']) for b in bar['beats'])


class VectorImportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'fixture.pdf'
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)

    def page(self):
        return self.doc.new_page(width=420,height=440)

    def convert(self, **overrides):
        self.doc.save(self.path)
        score, report = convert_pdf(self.path,overrides)
        verify = report['verification']
        if report['strings'] <= 7:
            self.assertEqual(0,verify['mismatches'],verify)
        else:
            self.assertIsNone(verify['mismatches'])
            self.assertTrue(verify['error'])
        return score, report

    def test_chord_ghost_dead_adaptive_6(self):
        page = self.page()
        system(page,step=9)
        for i,value in enumerate(('(0)',0,0,'X',0,0)):
            fret(page,160,i+1,value,step=9)
            head(page,160,91+9*i,step=9)
        page.draw_line((164.8,72),(164.8,136),width=.8)
        score, report = self.convert()
        self.assertEqual(report['strings'],6)
        self.assertEqual(report['notes'],6)
        self.assertEqual(report['bars'],1)
        self.assertEqual(len(score['tracks'][0]['measures'][0]['beats']),1)
        notes = score['tracks'][0]['measures'][0]['beats'][0]['notes']
        self.assertEqual(sorted(n['string'] for n in notes),[1,2,3,4,5,6])
        self.assertEqual({n['type'] for n in notes},{'normal','dead','ghost'})
        self.assertTrue(render_page_png(self.path).startswith(b'\x89PNG'))
        self.assertEqual(analyze_pdf(self.path)['notes'],6)

    def test_continuous_staff_tab_two_meters_beams_both_directions(self):
        p = self.page()
        system(p,strings=4,xs=(24,200,380))
        p.insert_text((34,92),'3/4',fontsize=10)
        p.insert_text((211,92),'6/8',fontsize=10)
        for x in (80,120,160):
            head(p,x,112)
            fret(p,x)
        for i in range(6):
            x = 240+i*22
            head(p,x,112)
            fret(p,x)
            side = 1 if i<3 else -1
            p.draw_line((x+side*3,112),(x+side*3,112-side*18),width=.7)
        p.draw_rect((243,93,287,96),color=None,fill=(0,))
        p.draw_rect((303,129,347,132),color=None,fill=(0,))
        score, report = self.convert()
        self.assertEqual([m['timeSignature'] for m in score['measures']],
                         [{'num':3,'den':4},{'num':6,'den':8}])
        self.assertEqual([duration(m) for m in score['tracks'][0]['measures']],[3.,3.])
        self.assertEqual(report['rhythmRepairs'],[])

    def test_two_pages_tempo_changes_key_and_dots(self):
        for tempo in (80, 125):
            p = self.page()
            system(p)
            p.insert_text((40,62),f'q = {tempo}',fontsize=10)
            p.insert_text((32,112),'b',fontsize=12)
            p.insert_text((44,108),'b',fontsize=12)
            p.insert_text((65,90),'3/4',fontsize=10)
            for x in (130,190):
                head(p,x,112)
                fret(p,x)
                p.draw_circle((x+7,110),1,color=None,fill=(0,))
        score, report = self.convert()
        self.assertEqual(report['key'],'BMajorFlat')
        self.assertEqual(score['meta']['tempo'],80)
        self.assertEqual(score['measures'][1]['tempo'],125)
        self.assertEqual([r['page'] for r in report['barDiagnostics']],[1,2])
        self.assertTrue(all(b['duration']['dotted'] for m in score['tracks'][0]['measures'] for b in m['beats']))
        self.assertEqual(report['rhythmRepairs'],[])

    def test_pure_staff_repeated_accidental_and_barline(self):
        p = self.page()
        system(p,strings=0,xs=(24,200,380))
        p.insert_text((72,124),'#',fontsize=12)
        for x in (80,155,260,330):
            head(p,x,124)
        score, report = self.convert(timeSignature='2/4')
        self.assertEqual(analyze_pdf(self.path)['dialect'],'staff')
        self.assertEqual(report['notes'],4)
        self.assertEqual([n['midi'] for m in score['tracks'][0]['measures']
            for b in m['beats'] for n in b['notes']],[65,65,64,64])

    def test_two_tracks_read_concurrently_and_align(self):
        p = self.page()
        for top, strings in ((100,6),(250,4)):
            system(p,top=top,strings=strings)
            for x in (100,160):
                head(p,x,top+12)
                fret(p,x,top=top)
        score, report = self.convert(meter=[2,4])
        self.assertEqual(report['tracks'],2)
        self.assertEqual(report['bars'],1)
        self.assertEqual([len(t['tuning']) for t in score['tracks']],[6,4])
        self.assertEqual([r['track'] for r in report['barDiagnostics']],[1,2])

    def test_two_guitars_connected_by_system_barline(self):
        p = self.page()
        for top in (100,250):
            system(p,top=top)
            head(p,100,top+12)
            fret(p,100,top=top)
        p.draw_line((24,100),(24,250),width=.65)
        score, report = self.convert(meter='1/4')
        self.assertEqual(report['tracks'],2)
        self.assertEqual(len(score['measures']),1)
        self.assertEqual([len(t['tuning']) for t in score['tracks']],[6,6])

    def test_5_string_bare_tab_6_8_spacing_repair(self):
        p = self.page()
        for y in range(148,185,9):
            p.draw_line((24,y),(380,y),width=.5)
        p.insert_text((40,124),'6/8',fontsize=10)
        for x in range(70,340,45):
            fret(p,x,string=5,value=12)
        score, report = self.convert()
        self.assertEqual(report['meter'],{'num':6,'den':8})
        self.assertEqual(report['strings'],5)
        self.assertEqual(report['barDiagnostics'][0]['inferred'],6)
        self.assertEqual(report['rhythmRepairs'][0]['after'],3)
        self.assertEqual(duration(score['tracks'][0]['measures'][0]),3.)

    def test_labeled_presets(self):
        for name,preset in (('Bass','bass_6_std'),('Banjo','banjo_5_std'),
                            ('Ukulele','ukulele_4_std'),('Guitar','guitar_7_std')):
            with self.subTest(name=name):
                n = len(TUNING_PRESETS[preset]['tuning'])
                with fitz.open() as doc:
                    p = doc.new_page(width=420,height=360)
                    system(p,strings=n)
                    p.insert_text((50,40),name,fontsize=18)
                    fret(p,150,string=n)
                    head(p,150,110)
                    path = self.path.with_name(name+'.pdf')
                    doc.save(path)
                score, report = convert_pdf(path)
                self.assertEqual(score['tracks'][0]['tuning'],TUNING_PRESETS[preset]['tuning'])
                self.assertEqual(report['verification']['mismatches'],0)

    def test_expanded_rest_and_uneven_length_meters(self):
        p = self.page()
        system(p,strings=4,xs=(24,200,380))
        p.insert_text((32,90),'7/8',fontsize=10)
        p.insert_text((208,90),'12/8',fontsize=10)
        p.insert_text((105,82),'3',fontsize=12)
        p.draw_rect((50,110,160,114),color=None,fill=(0,))
        score, report = self.convert()
        self.assertEqual(report['bars'],4)
        self.assertEqual([duration(m) for m in score['tracks'][0]['measures']],[3.5,3.5,3.5,6.])
        self.assertEqual(report['unresolvedBars'],[])

    def test_open_string_8(self):
        p = self.page()
        system(p,strings=8)
        head(p,150,112)
        fret(p,150,string=8)
        score, report = self.convert()
        self.assertEqual(report['strings'],8)
        self.assertEqual(score['tracks'][0]['measures'][0]['beats'][0]['notes'][0]['midi'],30)

    def test_labelled_techniques(self):
        page = self.page()
        system(page)
        for i,label in enumerate(('P.M.','N.H.','vib.','bend','sl.','H')):
            x = 70+50*i
            head(page,x,110)
            fret(page,x,string=3,value=7)
            page.insert_text((x-3,86),label,fontsize=9)
        score, report = self.convert(meter='6/4')
        effects = [b['notes'][0]['effect'] for b in score['tracks'][0]['measures'][0]['beats']]
        for d,key in zip(effects,('palmMute','harmonic','vibrato','bend','slide','hammer')):
            self.assertIn(key,d,effects)

    def test_tie_vs_legato_curve(self):
        page = self.page()
        system(page)
        for x,number in ((80,5),(125,5),(170,7)):
            head(page,x,112)
            fret(page,x,value=number)
        page.draw_bezier((81,106),(93,96),(108,96),(124,106),width=.6)
        page.draw_bezier((126,106),(138,96),(153,96),(169,106),width=.6)
        score, _ = self.convert(meter='3/4')
        a,b,c = [b['notes'][0] for b in score['tracks'][0]['measures'][0]['beats']]
        self.assertEqual([a['type'],b['type'],c['type']],['normal','tie','normal'])
        self.assertTrue(b['effect']['hammer'])

    def test_one_note_of_chord_sustains_without_second_fret(self):
        p = self.page()
        system(p)
        for i in range(3):
            head(p,80,106+6*i)
            fret(p,80,string=i+1)
        head(p,130,112)
        p.draw_bezier((81,106),(93,96),(108,96),(129,106),width=.6)
        score, report = self.convert(meter='2/4')
        self.assertEqual(report['notes'],3)
        self.assertEqual(report['verification']['notes'],4)
        sustained = score['tracks'][0]['measures'][0]['beats'][1]['notes']
        self.assertEqual([(n['string'],n['type']) for n in sustained],[(2,'tie')])

    def test_triplet_number_and_glyphs(self):
        p = self.page()
        system(p)
        for x in (120,160,200):
            head(p,x,112)
            fret(p,x)
        p.insert_text((158,84),'3',fontsize=10)
        score,report = self.convert(timeSignature='2/4')
        self.assertEqual(report['rhythmRepairs'],[])
        beats = score['tracks'][0]['measures'][0]['beats']
        self.assertTrue(all(b['duration']['tuplet']=={'enters':3,'times':2} for b in beats))

    def test_jianpu_two_pages_graphical_octaves_and_underlines(self):
        for _ in range(2):
            p = self.page()
            p.insert_text((25,40),'1=C  2/4   q=88',fontsize=16)
            for x in (60,90,120,150):
                p.insert_text((x,90),'3',fontsize=16)
                p.draw_circle((x+4.5,74),1.5,color=None,fill=(0,))
            p.draw_line((57,92),(164,92),width=1)
        score,report = self.convert()
        self.assertEqual(analyze_pdf(self.path)['dialect'],'jianpu')
        self.assertEqual(report['tempo'],88)
        self.assertEqual(report['bars'],2)
        self.assertEqual(report['notes'],8)
        self.assertEqual([r['page'] for r in report['barDiagnostics']],[1,2])
        for bar in score['tracks'][0]['measures']:
            self.assertEqual(duration(bar),2.)
            for beat in bar['beats']:
                self.assertEqual(beat['notes'][0]['midi'],52)

    def test_stacked_numbered_chord(self):
        p = self.page()
        p.insert_text((25,40),'1=C  1/4',fontsize=16)
        for i,value in enumerate(('5','3','1')):
            p.insert_text((80,70+16*i),value,fontsize=16)
        p.insert_text((45,102),'|',fontsize=16)
        p.insert_text((120,102),'|',fontsize=16)
        score,report = self.convert()
        self.assertEqual(report['bars'],1)
        self.assertEqual(report['notes'],3)
        self.assertEqual(sorted(n['midi'] for n in score['tracks'][0]['measures'][0]['beats'][0]['notes']),
                         [36,40,43])

    @unittest.skipUnless(all(find_spec(p) for p in ('rapidocr_onnxruntime','onnxruntime','PIL','numpy')),
                         'Install RapidOCR dependencies to test image recognition.')
    def test_scanned_tab_chord_with_real_rapidocr(self):
        with fitz.open() as text_doc:
            page = text_doc.new_page(width=420,height=300)
            system(page,xs=(24,220,380))
            for string in range(1,7):
                fret(page,170,string,12)
            picture = page.get_pixmap(matrix=fitz.Matrix(3,3))
            p = self.page()
            p.insert_image((0,0,420,300),pixmap=picture)
        score, report = self.convert(ocr=True)
        self.assertEqual(report['dialect'],'ocr-tab')
        self.assertEqual(report['bars'],2)
        self.assertEqual(report['strings'],6)
        self.assertEqual(report['notes'],6)
        self.assertLess(report['confidence'],.5)
        beats = score['tracks'][0]['measures'][0]['beats']
        self.assertEqual(len(beats),1)
        self.assertEqual({(n['string'],n['fret']) for n in beats[0]['notes']},
                         {(s,12) for s in range(1,7)})

    @unittest.skipUnless(all(find_spec(p) for p in ('rapidocr_onnxruntime','onnxruntime','PIL','numpy')),
                         'Install RapidOCR dependencies to test image recognition.')
    def test_image_only_numbered_notation_with_real_rapidocr(self):
        for digit in ('3','5'):
            with fitz.open() as text_doc:
                page = text_doc.new_page(width=420,height=300)
                page.insert_text((24,45),'1=C   4/4',fontsize=24)
                page.insert_text((24,90),' '.join([digit]*4),fontsize=24)
                picture = page.get_pixmap(matrix=fitz.Matrix(2,2))
                p = self.page()
                p.insert_image((0,0,420,300),pixmap=picture)
        score,report = self.convert(ocr=True)
        self.assertEqual(analyze_pdf(self.path)['dialect'],'scanned')
        self.assertEqual(report['dialect'],'ocr-jianpu')
        self.assertEqual(report['bars'],2)
        self.assertEqual(report['notes'],8)
        self.assertEqual([m['beats'][0]['notes'][0]['midi'] for m in score['tracks'][0]['measures']],[40,43])

    def test_gp5_smufl_grouped_chord_time_and_flats(self):
        page = {'lines':[[20,y,300,y,.4] for y in
                          (100,106,112,118,124,148,157,166,175,184,193)],
                'chars':[]}
        for x,y,cp in ((42,112,0xE260),(60,106,0xE083),(60,118,0xE084),
                       (100,112,0xE0A3),(100,118,0xE0A3),(108,112,0xE1E7)):
            page['chars'].append(dict(x=x,y=y,cp=cp,sz=22,f='Bravura'))
        for y in (151,160):
            page['chars'].append(dict(x=100,y=y,cp=48,sz=10,f='Arial'))
        data = {'pages':[page],'has_images':False}
        rows = gp5_parser.parse_bars(data,[[]])
        self.assertEqual(len(rows),1)
        self.assertEqual(len(rows[0]['ev']),1)
        self.assertEqual(len(rows[0]['tn']),2)
        self.assertEqual(rows[0]['sum'],3.)
        self.assertEqual(rows[0]['timeSignature'],{'num':3,'den':4})
        self.assertEqual(gp5_parser.guess(data,rows)['key'],'FMajor')

    def test_repair_per_bar_without_changing_meter(self):
        for n,d in ((2,4),(3,4),(4,4),(5,4),(6,8),(7,8),(9,8),(12,8)):
            meter = meter_quarters(dict(num=n,den=d))
            events = [dict(k='n',x=15*i,dur=1.,uncertain=True) for i in range(n)]
            fixes, notes = rhythm.repair([dict(num=1,meter=meter,ev=events)])
            if d==4:
                self.assertFalse(notes)
            else:
                self.assertEqual(fixes[0],[.5]*n)
                self.assertEqual(notes[0]['after'],meter)

    def test_reference_printed_frets_and_tied_notes(self):
        ref = Path.home() / 'Desktop' / 'pdf-tab-to-gp5' / '痛仰乐队-《西湖》-贝斯.pdf'
        if not ref.exists():
            self.skipTest('Reference PDF is not installed')
        score,report = convert_pdf(ref)
        self.assertEqual((report['bars'],report['notes']), (85,609))
        self.assertEqual((report['title'],report['tempo'],report['key']),('西湖',86,'FMajorSharp'))
        self.assertEqual(report['verification']['mismatches'],0)
        self.assertEqual(report['verification']['notes'],616)
        self.assertEqual(report['rhythmRepairs'],[])
        notes = [n for m in score['tracks'][0]['measures'] for b in m['beats'] for n in b['notes']]
        self.assertEqual(sum(n['type']=='tie' for n in notes),7)
        self.assertTrue(any('slide' in n['effect'] for n in notes))
        self.assertEqual(len(report['barDiagnostics']),85)


if __name__ == '__main__':
    unittest.main()
