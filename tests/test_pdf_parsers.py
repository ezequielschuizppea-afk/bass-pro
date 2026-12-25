"""PDF parser smoke tests using isolated notes, no score files required."""
import unittest
from backend.pdf_engine.staff_parser import parse as parse_staff, _pitch
from backend.pdf_engine.jianpu_parser import looks_like_jianpu, parse as parse_jianpu
from backend.pdf_engine.converter import _dialect, _verify
from backend.score_model import create_empty_score


class PdfParserTests(unittest.TestCase):
    def test_staff_single_note_and_natural(self):
        lines=[40,44,48,52,56]
        page={'lines':[[10,y,200,y,.2] for y in lines],
              'chars':[{'x':60,'y':56,'cp':0xE0A4,'sz':10,'f':'Bravura'}]}
        data={'pages':[page], 'has_images':False}
        self.assertEqual(_dialect(data),'staff')
        score,report=parse_staff(data,[[]])
        self.assertEqual(score['tracks'][0]['measures'][0]['beats'][0]['notes'][0]['midi'],64)
        # F5 in G major is F-sharp unless an explicit natural is present.
        self.assertEqual(_pitch(40,lines,False,1,None),78)
        self.assertEqual(_pitch(40,lines,False,1,0),77)
        self.assertIn(1,report['unresolvedBars'])
        piano,_=parse_staff(data,[[]],{'presetKey':'piano'})
        self.assertEqual(piano['tracks'][0]['tuning'],[])
        self.assertEqual(piano['tracks'][0]['measures'][0]['beats'][0]['notes'][0]['midi'],64)
        self.assertEqual(_verify(piano)['mismatches'],0)

    def test_isolated_jianpu_chord(self):
        chars=[]
        for y,line in [(10,'1=C'),(30,'(1 3 5)')]:
            for x,c in enumerate(line): chars.append({'x':x*6,'y':y,'cp':ord(c),'sz':10,'f':'Arial'})
        data={'pages':[{'chars':chars,'lines':[]}], 'has_images':False}
        self.assertTrue(looks_like_jianpu(data))
        score,report=parse_jianpu(data)
        self.assertEqual([n['midi'] for n in score['tracks'][0]['measures'][0]['beats'][0]['notes']], [36,40,43])
        self.assertEqual(report['dialect'],'jianpu')

    def test_verification_per_beat(self):
        score=create_empty_score(bars=1)
        result=_verify(score)
        self.assertEqual(result['mismatches'],0, result)
        self.assertIn('beat durations',result['checks'])
        self.assertIn('rest status',result['checks'])


if __name__ == '__main__':
    unittest.main()

