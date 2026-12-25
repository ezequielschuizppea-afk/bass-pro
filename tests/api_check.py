"""Opt-in HTTP regression check on a private loopback port using the local QA files.

Run D:\python.exe tests\api_check.py. No downloads or desktop writes are needed.
"""
from collections import Counter
import copy
import io
import json
from pathlib import Path
import sys
from threading import Thread
import zipfile

import requests
from werkzeug.serving import make_server, WSGIRequestHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.server import app, RUNTIME

DESKTOP = Path.home() / 'Desktop'
GP = DESKTOP / '贝斯谱/轻音少女/Cagayake Girls.gp'
PDF = DESKTOP / 'pdf-tab-to-gp5/痛仰乐队-《西湖》-贝斯.pdf'


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass  # Expected 4xx cases are counted separately below.


def pitches(track):
    return [[sorted(n['midi'] for n in b['notes']) for b in m['beats']] for m in track['measures']]


def check(base, client):
    counts = Counter()

    def call(route, body=None, *, file=None, status=200, method=None, raw=None):
        method = method or ('POST' if body is not None or file or raw is not None else 'GET')
        response = client.request(method, base + '/api/' + route, timeout=40, allow_redirects=False,
                                  json=body, files={'file': file} if file else None, data=raw,
                                  headers={'Content-Type': 'application/json'} if raw is not None else {})
        assert response.status_code == status, (route, response.status_code, response.content[:180])
        counts[status] += 1
        if status >= 400:
            assert response.headers['Content-Type'].startswith('application/json')
            error = response.json()['error']
            assert isinstance(error, str) and error.strip() and 'Traceback' not in error
        return response

    assert call('health').json() == {'status': 'ok', 'service': 'Bass Pro'}
    options = call('presets').json()
    assert len(options['keySignatures']) == 15 and len(options['jianpuExamples']) == 4
    assert [x['program'] for x in options['gmInstruments']] == list(range(128))
    assert len(options['tuningPresets']) == 15
    for key, preset in options['tuningPresets'].items():
        new = call('score/new', {'title': '六八拍', 'bars': 2, 'presetKey': key, 'tempo': 86,
                                 'timeSignature': '6/8', 'keySignature': 'B♭'}).json()
        assert new['meta']['title'] == '六八拍' and new['meta']['keySignature'] == 'BMajorFlat'
        assert new['meta']['tempo'] == 86 and new['meta']['timeSignature'] == {'num': 6, 'den': 8}
        track = new['tracks'][0]
        assert track['instrument'] == preset['instrument'] and track['tuning'] == preset['tuning']
        assert [len(m['beats']) for m in track['measures']] == [6, 6]
        assert all(b['isRest'] and b['duration']['value'] == 8 for m in track['measures'] for b in m['beats'])
    score = call('demo').json()
    assert len(score['tracks']) == 3 and len(score['measures']) == 4
    score['meta']['title'] = '中文回读'
    score['tracks'][0]['name'] = '贝斯'
    source = list(map(pitches, score['tracks']))
    sizes = {}
    for fmt in ('gp5', 'gp4', 'gp3', 'mid', 'musicxml', 'json', 'jianpu'):
        exported = call('score/export', {'score': score, 'format': fmt})
        ext = 'txt' if fmt == 'jianpu' else fmt
        assert exported.headers['Content-Disposition'].startswith('attachment;')
        assert '.' + ext in exported.headers['Content-Disposition']
        sizes[fmt] = len(exported.content)
        assert sizes[fmt] > 0
        if fmt == 'jianpu':
            text = exported.content.decode('utf-8')
            assert '中文回读' in text and '贝斯' in text and '1=G' in text
            assert pitches(call('jianpu/to-score', {'text': text}).json()['tracks'][0]) == source[0]
            continue
        files = {ext: exported.content}
        if fmt == 'musicxml':
            compressed = io.BytesIO()
            with zipfile.ZipFile(compressed, 'w', zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('score.xml', exported.content)
            files.update(xml=exported.content, mxl=compressed.getvalue())
        if fmt == 'mid':
            assert exported.content.startswith(b'MThd')
            files['midi'] = exported.content
        for suffix, payload in files.items():
            opened = call('score/open', file=('中文回读.' + suffix, payload)).json()
            assert opened['meta']['title'] == score['meta']['title'], suffix
            assert [t['name'] for t in opened['tracks']] == [t['name'] for t in score['tracks']], suffix
            assert list(map(pitches, opened['tracks'])) == source, suffix
            if fmt == 'json':
                assert opened == score
    print('PASS demo, 15 presets, 15 key signatures, 128 GM programs, downloads (bytes)', sizes)
    gp = call('score/open', file=(GP.name, GP.read_bytes()))
    assert gp.headers['Content-Encoding'] == 'gzip' and 'parse;dur=' in gp.headers['Server-Timing']
    imported = gp.json()
    assert len(imported['measures']) == 174
    assert [sum(len(b) for bar in pitches(t) for b in bar) for t in imported['tracks']] == [
        1272, 494, 3476, 3661, 961, 2379]
    print('PASS GPIF gzip upload, 6 tracks, 174 bars, 12243 notes', gp.headers['Server-Timing'])

    tuning = [43, 38, 33, 26]
    changed = call('score/refinger', {'score': score, 'trackIndex': 0, 'tuning': tuning}).json()
    assert changed['tracks'][1:] == score['tracks'][1:]
    bass = changed['tracks'][0]
    assert bass['tuning'] == tuning and pitches(bass) == source[0]
    for m in bass['measures']:
        for b in m['beats']:
            assert all(tuning[n['string'] - 1] + n['fret'] == n['midi'] for n in b['notes'])
    for params, indices in [({'trackIndex': 0}, [0]), ({'newKey': 'B♭'}, [0, 1])]:
        moved = call('score/transpose', {'score': score, 'semitones': 3, **params}).json()
        for i, tr in enumerate(moved['tracks']):
            if i in indices:
                assert pitches(tr) == [[[n + 3 for n in b] for b in m] for m in source[i]]
            else:
                assert tr == score['tracks'][i]
        assert moved['meta']['keySignature'] == ('BMajorFlat' if 'newKey' in params else 'GMajor')

    chord = call('jianpu/to-score', {'text': '1=C 4/4 | (1 3 5) - - - {词} |'}).json()
    assert pitches(chord['tracks'][0]) == [[[36, 40, 43]]]
    labels = set()
    for key in 'CGD':
        text = call('jianpu/from-score', {'score': chord, 'targetKey': key}).json()['text']
        assert f'1={key}' in text and '{词}' in text
        labels.add(text.split('|')[1])
        restored = call('jianpu/to-score', {'text': text}).json()
        assert pitches(restored['tracks'][0]) == pitches(chord['tracks'][0])
    assert len(labels) == 3
    print('PASS refinger, single/all transposition, drums unchanged, C/G/D movable Do')

    # Some project writers serialize integral MIDI fields with a decimal point.
    numeric = copy.deepcopy(score)
    numeric['measures'][0]['repeatAlternative'] = 1.0
    beat = numeric['tracks'][0]['measures'][0]['beats'][0]
    beat['notes'][0].update(midi=31.0, string=4.0)
    beat['duration']['value'] = float(beat['duration']['value'])
    project = json.dumps(numeric).encode()
    restored = call('score/open', file=('numbers.json', project)).json()
    assert type(restored['measures'][0]['repeatAlternative']) is int
    assert type(restored['tracks'][0]['measures'][0]['beats'][0]['notes'][0]['midi']) is int
    for fmt in ('musicxml', 'jianpu'):
        assert call('score/export', {'score': numeric, 'format': fmt}).content

    for ext in ('gp', 'gp3', 'gp4', 'gp5', 'mid', 'midi', 'xml', 'musicxml', 'mxl', 'json', 'unknown'):
        call('score/open', file=('损坏.' + ext, b'not a score'), status=400)
    call('score/open', method='POST', status=400)
    call('score/open', file=('empty.json', b''), status=400)
    call('score/open', file=('bad.json', b'{"tracks":[]}'), status=400)
    call('score/new', raw=b'{', status=400)
    for route in ('score/new', 'score/export', 'score/transpose', 'score/refinger',
                  'jianpu/from-score', 'jianpu/to-score', 'pdf/convert'):
        call(route, [], status=400)
    for params in [{'title': {}}, {'bars': 0}, {'preset': []}, {'timeSig': '4/3'}, {'tempo': 401}]:
        call('score/new', params, status=400)
    for route, params in [
        ('score/export', {'format': 'unknown'}), ('score/export', {'encoding': 'invalid'}),
        ('score/transpose', {'semitones': 0.5}), ('score/transpose', {'trackIndex': 3}),
        ('score/transpose', {'newKey': 'Z'}), ('score/refinger', {'tuning': [128]}),
        ('score/refinger', {'trackIndex': -1}), ('jianpu/from-score', {'trackIndex': 3}),
        ('jianpu/from-score', {'targetKey': 'Z'}),
    ]:
        call(route, {'score': score, **params}, status=400)
    for params in [{'text': ''}, {'text': '(1 3'}, {'text': '1', 'title': {}},
                   {'text': '1', 'artist': []}, {'text': '1', 'key': 'Q'}]:
        call('jianpu/to-score', params, status=400)
    call('missing', status=404)

    call('pdf/analyze', file=('broken.pdf', b'not a PDF'), status=400)
    call('pdf/analyze', file=('wrong.txt', b'x'), status=400)
    analysis = call('pdf/analyze', file=(PDF.name, PDF.read_bytes())).json()
    token = analysis['sessionId']
    try:
        assert (analysis['pages'], analysis['bars'], analysis['notes']) == (3, 85, 609)
        images = set()
        for i in range(analysis['pages']):
            png = call(f'pdf/preview/{token}/{i}')
            assert png.headers['Content-Type'] == 'image/png' and 'no-store' in png.headers['Cache-Control']
            assert png.content.startswith(b'\x89PNG\r\n\x1a\n')
            images.add(png.content)
        assert len(images) == analysis['pages']
        call(f'pdf/preview/{token}/3', status=400)
        for opts in [{'instrument': 999}, {'instrument': 1.3}, {'instrumentName': ['x']},
                     {'tuning': [127] * 4}, {'tempo': 0}, {'timeSignature': '3/0'}, {'ocr': 'false'}]:
            call('pdf/convert', {'sessionId': token, 'overrides': opts}, status=400)
        call('pdf/convert', {'sessionId': token, 'verify': 'false'}, status=400)
        result = call('pdf/convert', {'sessionId': token}).json()
        report = result['report']
        assert (report['title'], report['bars'], report['notes'], report['key'], report['tempo']) == (
            '西湖', 85, 609, 'FMajorSharp', 86)
        assert report['verification']['mismatches'] == 0 and report['verification']['notes'] == 616
        assert len(report['barDiagnostics']) == 85 and not report['unresolvedBars']
        assert result['score']['measures'][0]['marker']['title'] == '前奏1.1'
        alternate = call('pdf/convert', {'sessionId': token, 'verify': False,
                                         'overrides': {'tempo': 88, 'key': 'G'}}).json()
        assert alternate['score']['meta']['keySignature'] == 'GMajor'
        assert alternate['score']['meta']['tempo'] == 88 and 'verification' not in alternate['report']
    finally:
        call('pdf/session/' + token, method='DELETE', status=204)
    assert not (RUNTIME / (token + '.pdf')).exists()
    call('pdf/convert', {'sessionId': token}, status=400)
    call(f'pdf/preview/{token}/0', status=400)
    print('PASS PDF: 3 distinct PNGs, 85 bars, 609 notes, 616 events, 0 mismatches, overrides and cleanup')
    print('PASS HTTP', sum(counts.values()), 'requests', dict(counts))


if __name__ == '__main__':
    with make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with requests.Session() as client:
                client.trust_env = False
                check(f'http://127.0.0.1:{server.server_port}', client)
        finally:
            server.shutdown()
            worker.join()
