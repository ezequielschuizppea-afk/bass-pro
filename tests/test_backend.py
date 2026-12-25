"""Integration checks for the score model, interchange, and local API."""
import copy
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.score_model import auto_fingering_sequence, create_demo_score, transpose_score
from backend.jianpu import parse_jianpu_text, track_to_jianpu_text
from backend.gtp_io import read_gtp, write_gtp
from backend.server import app
from backend.pdf_engine import analyze_pdf, convert_pdf


def pitches(track):
    return [sorted(n['midi'] for n in beat.get('notes', []))
            for measure in track['measures'] for beat in measure['beats'] if beat.get('notes')]


class ModelTests(unittest.TestCase):
    def test_fingering_and_transpose(self):
        tuning = [43, 38, 33, 28]
        positions = auto_fingering_sequence([[40], [43, 47]], tuning)
        for notes, fingering in zip([[40], [43, 47]], positions):
            self.assertEqual(notes, [tuning[s - 1] + f for s, f in fingering])
        self.assertEqual(len({s for s, _ in positions[1]}), 2)
        score = create_demo_score()
        original = pitches(score['tracks'][0])
        changed = transpose_score(score, 2)
        self.assertEqual(pitches(changed['tracks'][0]), [[n + 2 for n in chord] for chord in original])
        self.assertEqual(pitches(changed['tracks'][2]), pitches(score['tracks'][2]))
        for measure in changed['tracks'][0]['measures']:
            for beat in measure['beats']:
                for note in beat.get('notes', []):
                    self.assertEqual(note['midi'], changed['tracks'][0]['tuning'][note['string'] - 1] + note['fret'])

    def test_jianpu_pitch_roundtrip(self):
        score = create_demo_score()
        for index, preset in ((0, 'bass_4_std'), (1, 'guitar_6_std')):
            text = track_to_jianpu_text(score, index, 'FMajor')
            parsed = parse_jianpu_text(text, preset_key=preset)
            self.assertEqual(pitches(score['tracks'][index]), pitches(parsed['tracks'][0]))
            self.assertEqual(parsed['meta']['tempo'], score['meta']['tempo'])

    def test_gtp_multitrack_roundtrip(self):
        score = create_demo_score()
        score['meta'].update(title='\u897f\u6e56', encoding='gbk')
        score['measures'][0]['repeatOpen'] = True
        score['measures'][1].update(repeatClose=2, tempo=86, marker={'title': '\u6bb5\u843d'})
        for version in ((3, 0, 0), (4, 0, 0), (5, 1, 0)):
            with self.subTest(version=version):
                data, encoding = write_gtp(score, version=version)
                parsed = read_gtp(data, encoding=encoding)
                self.assertEqual(parsed['meta']['title'], score['meta']['title'])
                self.assertEqual(len(parsed['tracks']), 3)
                self.assertTrue(parsed['tracks'][2]['isPercussion'])
                self.assertEqual(len(parsed['measures']), len(score['measures']))
                self.assertEqual(pitches(parsed['tracks'][0]), pitches(score['tracks'][0]))
                self.assertEqual(parsed['measures'][1]['repeatClose'], 2)
                if version[0] == 5:
                    self.assertEqual(parsed['measures'][1]['tempo'], 86)
                    self.assertEqual(parsed['measures'][1]['marker']['title'], '\u6bb5\u843d')

    def test_export_rejects_unrepresentable_strings(self):
        score = create_demo_score()
        score['tracks'][0]['tuning'] = [64, 59, 55, 50, 45, 40, 35, 30]
        with self.assertRaises(ValueError):
            write_gtp(score)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.score = create_demo_score()

    def test_main_endpoints(self):
        for path in ('/api/health', '/api/presets', '/api/demo'):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        requests = [('/api/score/new', {}),
                    ('/api/score/refinger', {'score': self.score, 'trackIndex': 0}),
                    ('/api/score/transpose', {'score': self.score, 'semitones': 1}),
                    ('/api/jianpu/from-score', {'score': self.score, 'trackIndex': 0})]
        for path, body in requests:
            response = self.client.post(path, json=body)
            self.assertEqual(response.status_code, 200, (path, response.get_data(as_text=True)))
        text = track_to_jianpu_text(self.score)
        self.assertEqual(self.client.post('/api/jianpu/to-score', json={'text': text}).status_code, 200)
        for fmt in ('gp3', 'gp4', 'gp5', 'mid', 'musicxml', 'jianpu', 'json'):
            with self.subTest(fmt=fmt):
                response = self.client.post('/api/score/export', json={'score': self.score, 'format': fmt})
                self.assertEqual(response.status_code, 200, response.data[:300])
                if fmt != 'jianpu':
                    opened = self.client.post('/api/score/open', data={'file': (io.BytesIO(response.data), 'score.' + fmt)})
                    self.assertEqual(opened.status_code, 200, opened.get_data(as_text=True)[:300])

    def test_pdf_api(self):
        reference = Path('C:/Users/\u9648/Desktop/pdf-tab-to-gp5/\u75db\u4ef0\u4e50\u961f-\u300a\u897f\u6e56\u300b-\u8d1d\u65af.pdf')
        if not reference.exists():
            self.skipTest('Reference PDF is not installed')
        with reference.open('rb') as handle:
            response = self.client.post('/api/pdf/analyze', data={'file': (handle, 'reference.pdf')})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True)[:300])
        session = response.get_json()['sessionId']
        preview = self.client.get(f'/api/pdf/preview/{session}/0')
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.mimetype, 'image/png')
        result = self.client.post('/api/pdf/convert', json={'sessionId': session, 'verify': True})
        self.assertEqual(result.status_code, 200, result.get_data(as_text=True)[:300])
        self.assertEqual(result.get_json()['report']['verification']['mismatches'], 0)


class PdfTests(unittest.TestCase):
    def test_reference_pdf(self):
        reference = Path('C:/Users/\u9648/Desktop/pdf-tab-to-gp5/\u75db\u4ef0\u4e50\u961f-\u300a\u897f\u6e56\u300b-\u8d1d\u65af.pdf')
        if not reference.exists():
            self.skipTest('Reference PDF is not installed')
        analysis = analyze_pdf(str(reference))
        self.assertEqual((analysis['bars'], analysis['notes']), (85, 609))
        score, report = convert_pdf(str(reference), verify=True)
        self.assertEqual(len(score['measures']), 85)
        self.assertEqual(score['meta']['title'], '\u897f\u6e56')
        self.assertEqual(score['meta']['keySignature'], 'FMajorSharp')
        self.assertEqual(score['meta']['tempo'], 86)
        self.assertEqual(report['verification']['mismatches'], 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
