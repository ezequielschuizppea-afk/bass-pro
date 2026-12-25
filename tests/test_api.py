"""End-to-end local HTTP contract tests, with isolated upload sessions."""
import copy
import gzip
import io
import json
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import fitz

from backend import server
from backend.score_model import create_demo_score


class ApiCase(unittest.TestCase):
    def setUp(self):
        self.client = server.app.test_client()

    def assert_error(self, response, status=400):
        self.assertEqual(response.status_code, status, response.data[:150])
        self.assertTrue(response.is_json)
        message = response.get_json()['error']
        self.assertIsInstance(message, str)
        self.assertTrue(message.strip())
        self.assertNotIn('Traceback', message)

    def upload(self, name, content, endpoint='/api/score/open'):
        return self.client.post(endpoint, data={'file': (io.BytesIO(content), name)})


class ScoreApiTests(ApiCase):
    def test_gpx_upload_reaches_reader(self):
        with patch.object(server, 'read_gtp', return_value=create_demo_score()) as read:
            self.assertEqual(self.upload('staff.GPX', b'BCFZ').status_code, 200)
            self.assertEqual(read.call_args.kwargs['filename'], 'staff.GPX')

    def test_gp_upload_stream_and_gzip_negotiation(self):
        self.assertGreater(server.app.config['MAX_CONTENT_LENGTH'], 64 * 1024 * 1024)
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as z:
            z.writestr('Content/Audio/backing.wav', bytes(1024 * 1024))
            z.writestr('Content/score.gpif', b'<GPIF/>')
        demo = create_demo_score()

        def check_stream(stream, filename, encoding, audio_sink=None):
            self.assertTrue(stream.seekable())
            self.assertIsNotNone(audio_sink)
            with zipfile.ZipFile(stream) as z:
                self.assertEqual(z.read('Content/score.gpif'), b'<GPIF/>')
            return demo

        with patch.object(server, 'read_gtp', side_effect=check_stream):
            for accepted, zipped in [('gzip, deflate', True), ('gzip;q=0, br', False)]:
                res = self.client.post('/api/score/open', headers={'Accept-Encoding': accepted},
                                       data={'file': (io.BytesIO(data.getvalue()), 'mix.gp')})
                res.request.input_stream.close()
                self.assertEqual(res.status_code, 200)
                self.assertIn('Accept-Encoding', res.vary)
                self.assertIn('parse;dur=', res.headers['Server-Timing'])
                self.assertEqual(res.headers.get('Content-Encoding'), 'gzip' if zipped else None)
                self.assertEqual(json.loads(gzip.decompress(res.data) if zipped else res.data), demo)

    def test_new_ukulele_in_flat_compound_meter(self):
        response = self.client.post('/api/score/new', json={
            'preset': 'ukulele_4_std', 'bars': 2, 'key': 'Bb', 'timeSig': '6/8',
            'tempo': 86, 'title': '练习',
        })
        self.assertEqual(response.status_code, 200)
        score = response.get_json()
        self.assertEqual(score['meta']['keySignature'], 'BMajorFlat')
        self.assertEqual(score['meta']['timeSignature'], {'num': 6, 'den': 8})
        self.assertEqual(score['tracks'][0]['tuning'], [69, 64, 60, 67])
        self.assertEqual([len(m['beats']) for m in score['tracks'][0]['measures']], [6, 6])
        saved = self.client.post('/api/score/export', json={'score': score, 'format': 'json'})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.mimetype, 'application/json')
        self.assertIn('attachment', saved.headers['Content-Disposition'])
        opened = self.upload('练习.JSON', b'\xef\xbb\xbf' + saved.data)
        self.assertEqual(opened.get_json(), score)

    def test_invalid_requests_and_parameters(self):
        self.assert_error(self.client.post('/api/score/new', data='[1]', content_type='application/json'))
        self.assert_error(self.client.post('/api/score/new', data='{', content_type='application/json'))
        for params in [{'bars': 0}, {'bars': True}, {'bars': 2.7}, {'bars': 1001},
                       {'tempo': 19}, {'tempo': 60.99}, {'presetKey': 'unknown'},
                       {'key': 'Z'}, {'timeSig': '3/0'}, {'timeSig': [3.5, 4]}]:
            with self.subTest(params=params):
                self.assert_error(self.client.post('/api/score/new', json=params))
        for params in [{'text': ''}, {'text': '1', 'baseOctave': 20}, {'text': '1', 'tempo': 0},
                       {'text': '(1 3'}, {'text': '1', 'key': 'Q'}]:
            with self.subTest(params=params):
                self.assert_error(self.client.post('/api/jianpu/to-score', json=params))

    def test_invalid_uploads_return_json_diagnostics(self):
        self.assert_error(self.client.post('/api/score/open'))
        for ext in ('gp3', 'gp4', 'gp5', 'gpx', 'gp', 'mid', 'midi', 'musicxml', 'xml', 'mxl', 'json', 'unknown'):
            with self.subTest(ext=ext):
                self.assert_error(self.upload('invalid.' + ext, b'not a score'))
        for data in [b'', b'[]', b'{}', b'{"meta": {}, "measures": [], "tracks": []}']:
            with self.subTest(content=data):
                self.assert_error(self.upload('score.json', data))
        with patch.dict(server.app.config, MAX_CONTENT_LENGTH=64):
            self.assert_error(self.upload('score.gp5', b'0' * 128), 413)

    def test_explicit_gp_code_pages_and_invalid_codec_requests(self):
        score = create_demo_score()
        score['meta']['title'] = '西湖'
        for codec in ('cp936', 'utf8'):
            saved = self.client.post('/api/score/export', json={
                'score': score, 'format': 'gp5', 'encoding': codec,
            })
            self.assertEqual(saved.status_code, 200, saved.data[:100])
            loaded = self.client.post('/api/score/open', data={
                'file': (io.BytesIO(saved.data), 'score.gp5'), 'encoding': codec,
            })
            self.assertEqual(loaded.get_json()['meta']['title'], '西湖')
        for codec in ('bad-codec', ['gbk'], 'utf-16'):
            self.assert_error(self.client.post('/api/score/export', json={
                'score': score, 'format': 'gp5', 'encoding': codec,
            }))

    def test_invalid_nested_fields_on_open_and_export(self):
        s = create_demo_score()
        track = ('tracks', 0)
        beat = track + ('measures', 0, 'beats', 0)
        note = beat + ('notes', 0)
        for field, value in [
            (('meta', 'tempo'), 0), (('measures', 0, 'repeatClose'), 10000),
            (('measures', 0, 'tempoChanges'), [{'position': 2, 'bpm': 96}]),
            (('measures', 0, 'tempoChanges'), [{'position': 0.5, 'bpm': 0}]),
            (('measures', 0, 'marker'), {}), (track + ('measures',), []),
            (track + ('tuning',), [-1]), (track + ('instrument',), 1000),
            (track + ('channel',), 80), (track + ('fretCount',), -1),
            (track + ('pan',), 500), (beat + ('duration', 'value'), True),
            (beat + ('duration', 'tuplet'), {'enters': 0, 'times': 2}),
            (beat + ('effect',), 'vibrato'), (note + ('effect',), {'bend': 1}),
            (note + ('effect',), {'bend': {'semitones': 1, 'points': [{'offset': -1, 'semitones': 2}]}}),
            (note + ('midi',), 128), (note + ('string',), 0), (note + ('velocity',), 300)
        ]:
            with self.subTest(field=field, value=value):
                score = copy.deepcopy(s)
                obj = score
                for k in field[:-1]:
                    obj = obj[k]
                obj[field[-1]] = value
                self.assert_error(self.client.post('/api/score/export', json={'score': score, 'format': 'gp5'}))
                self.assert_error(self.upload('invalid.json', json.dumps(score).encode()))

    def test_meter_string_in_nested_score_is_normalized_or_rejected(self):
        s = create_demo_score()
        s['measures'][0]['timeSignature'] = '3/4'
        response = self.client.post('/api/score/export', json={'score': s, 'format': 'gp5'})
        if response.status_code == 400:
            self.assert_error(response)
        else:
            self.assertEqual(response.status_code, 200)
            result = self.upload('score.gp5', response.data).get_json()
            self.assertEqual(result['measures'][0]['timeSignature'], {'num': 3, 'den': 4})

    def test_transpose_one_track_and_refinger(self):
        score = create_demo_score()
        moved = self.client.post('/api/score/transpose', json={
            'score': score, 'trackIndex': 0, 'semitones': 2,
        }).get_json()
        self.assertEqual(moved['tracks'][1:], score['tracks'][1:])
        self.assertEqual(moved['measures'], score['measures'])
        self.assertEqual(moved['tracks'][0]['measures'][0]['beats'][0]['notes'][0]['midi'], 33)
        tuning = [43, 38, 33, 26]
        edited = self.client.post('/api/score/refinger', json={'score': moved, 'trackIndex': 0, 'tuning': tuning})
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.get_json()['tracks'][0]['tuning'], tuning)
        for url, options in [
                ('/api/score/refinger', {'tuning': [-1]}), ('/api/score/transpose', {'trackIndex': -1}),
                ('/api/jianpu/from-score', {'targetKey': 'Z'}), ('/api/jianpu/from-score', {'trackIndex': 9}),
                ('/api/score/export', {'format': 'unknown'})]:
            with self.subTest(url=url, options=options):
                self.assert_error(self.client.post(url, json={'score': score, **options}))

    def test_jianpu_gp5_and_text_download_keep_target_key_and_pitches(self):
        score = self.client.post('/api/jianpu/to-score', json={
            'text': '1=C 3/4 | [1,3,5] - - |', 'presetKey': 'guitar_6_std', 'title': '和弦',
        }).get_json()
        exported = self.client.post('/api/score/export', json={'score': score, 'format': 'gp5'})
        self.assertEqual(exported.status_code, 200, exported.data[:100])
        opened = self.upload('和弦.gp5', exported.data).get_json()
        self.assertEqual(opened['meta']['title'], '和弦')
        params = {'score': opened, 'trackIndex': 0, 'targetKey': 'Bb'}
        text = self.client.post('/api/jianpu/from-score', json=params).get_json()['text']
        self.assertIn('1=Bb', text)
        saved = self.client.post('/api/score/export', json={**params, 'format': 'txt'})
        self.assertEqual(saved.mimetype, 'text/plain')
        self.assertEqual(saved.data.decode(), text)
        back = self.client.post('/api/jianpu/to-score', json={'text': text, 'preset': 'guitar_6_std'}).get_json()
        notes = back['tracks'][0]['measures'][0]['beats'][0]['notes']
        self.assertEqual(sorted(n['midi'] for n in notes), [48, 52, 55])


class PdfSessionTests(ApiCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory(dir=server.RUNTIME)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for scope in [patch.object(server, 'RUNTIME', self.folder), patch.dict(server._sessions, {}, clear=True)]:
            scope.start()
            self.addCleanup(scope.stop)
        with fitz.open() as pdf:
            page = pdf.new_page(width=300, height=180)
            page.insert_text((25, 30), '1=C 3/4 q=90')
            page.insert_text((25, 55), '| (1 3 5) - - |')
            self.raw = pdf.tobytes()

    def analyze(self):
        response = self.upload('练习.pdf', self.raw, '/api/pdf/analyze')
        self.assertEqual(response.status_code, 200, response.data[:150])
        report = response.get_json()
        self.assertEqual(report['pages'], 1)
        return report['sessionId']

    def test_preview_conversion_close_and_cleanup(self):
        token = self.analyze()
        path = server._sessions[token][0]
        self.assertTrue(path.is_file())
        preview = self.client.get(f'/api/pdf/preview/{token}/0')
        self.assertEqual(preview.status_code, 200)
        self.assertTrue(preview.data.startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertTrue(preview.cache_control.no_store)
        self.assert_error(self.client.get(f'/api/pdf/preview/{token}/1'))
        req = {'sessionId': token, 'overrides': {'keySignature': 'B', 'tempo': 72, 'presetKey': 'guitar_6_std'}}
        result = self.client.post('/api/pdf/convert', json=req)
        self.assertEqual(result.status_code, 200, result.data[:150])
        data = result.get_json()
        self.assertEqual(data['report']['verification']['mismatches'], 0)
        self.assertEqual(data['score']['meta']['tempo'], 72)
        self.assertEqual(data['score']['meta']['keySignature'], 'BMajor')
        self.assertEqual(len(data['score']['tracks'][0]['tuning']), 6)
        without = self.client.post('/api/pdf/convert', json={**req, 'verify': False}).get_json()
        self.assertNotIn('verification', without['report'])
        for _ in range(2):
            self.assertEqual(self.client.delete(f'/api/pdf/session/{token}').status_code, 204)
        self.assertFalse(path.exists())
        self.assert_error(self.client.post('/api/pdf/convert', json=req))
        self.assert_error(self.client.get(f'/api/pdf/preview/{token}/0'))

    def test_cache_eviction_and_idle_timeout(self):
        with patch.object(server, '_SESSION_LIMIT', 2), patch.object(server, 'monotonic') as clock:
            clock.return_value = 10
            first = self.analyze()
            clock.return_value = 20
            second = self.analyze()
            clock.return_value = 30
            self.assertEqual(self.client.get(f'/api/pdf/preview/{first}/0').status_code, 200)
            clock.return_value = 40
            latest = self.analyze()
            self.assertEqual(set(server._sessions), {first, latest})
            self.assert_error(self.client.get(f'/api/pdf/preview/{second}/0'))
            self.assertEqual(len(list(self.folder.glob('*.pdf'))), 2)
            clock.return_value += server._SESSION_TIMEOUT + 1
            self.assert_error(self.client.get(f'/api/pdf/preview/{latest}/0'))
            self.assertFalse(server._sessions)
            self.assertFalse(list(self.folder.iterdir()))

    def test_failed_upload_and_override_validation(self):
        for name in ('invalid.pdf', 'wrong.txt'):
            self.assert_error(self.upload(name, b'not a PDF', '/api/pdf/analyze'))
        self.assertFalse(list(self.folder.iterdir()))
        token = self.analyze()
        for opts in [[], {'tempo': -1}, {'timeSignature': '2/0'}, {'keySignature': 'bad'}, {'preset': 'bad'}]:
            with self.subTest(overrides=opts):
                self.assert_error(self.client.post('/api/pdf/convert', json={'sessionId': token, 'overrides': opts}))


class SpaTests(ApiCase):
    def test_real_frontend_and_unknown_routes(self):
        self.assert_error(self.client.get('/api/unknown'), 404)
        self.assert_error(self.client.get('/api'), 404)
        self.assertEqual(self.client.get('/assets/missing.js').status_code, 404)
        if not (server.DIST / 'index.html').is_file():
            self.assertEqual(self.client.get('/').status_code, 503)
            return
        with self.client.get('/') as root, self.client.get('/scores/edit/42') as nested:
            self.assertEqual(root.status_code, 200)
            self.assertEqual(root.mimetype, 'text/html')
            self.assertEqual(root.data, nested.data)
            assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', root.get_data(as_text=True))
            self.assertTrue(assets)
            for asset in assets:
                with self.client.get(asset) as response:
                    self.assertEqual(response.status_code, 200)
                    self.assertNotEqual(response.mimetype, 'text/html')
                    self.assertTrue(response.data)
