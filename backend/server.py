# -*- coding: utf-8 -*-
"""Local Flask API for Bass Pro."""
from __future__ import annotations

import atexit
import copy
import gzip
import io
import json
import math
import os
import sys
from contextlib import contextmanager
from pathlib import Path
import tempfile
from threading import RLock
from time import monotonic, perf_counter
import uuid
import zipfile

from flask import Flask, jsonify, request, send_file, send_from_directory
from flask_cors import CORS
from werkzeug.security import safe_join
from werkzeug.exceptions import HTTPException

from .audio_store import AudioStore, ALLOWED_AUDIO_EXTS
from .score_model import (TUNING_PRESETS, KEY_SIGNATURES, JIANPU_KEY_TO_NAME, create_empty_score,
                          create_demo_score, refinger_track, transpose_score)
from .jianpu import JIANPU_EXAMPLES, parse_jianpu_text, track_to_jianpu_text
from .gtp_io import read_gtp, write_gtp, import_music_file, export_midi_bytes, export_musicxml_bytes

if getattr(sys, 'frozen', False):
    ROOT = Path(getattr(sys, '_MEIPASS', Path(sys.executable).resolve().parent))
    DIST = ROOT / 'frontend' / 'dist'
    RUNTIME = Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()) / 'BassPro' / 'runtime'
else:
    ROOT = Path(__file__).resolve().parent.parent
    DIST = ROOT / 'frontend' / 'dist'
    RUNTIME = ROOT / '.runtime'
RUNTIME.mkdir(parents=True, exist_ok=True)
_audio_store = AudioStore(RUNTIME / 'audio')
# music21's temporary files should stay within the project workspace.
tempfile.tempdir = str(RUNTIME)
_sessions = {}
_pdf_lock = RLock()
_SESSION_TIMEOUT = 3600
_SESSION_LIMIT = 12

app = Flask(__name__, static_folder=None)
app.json.ensure_ascii = False
app.json.sort_keys = False
# Allow GP7/8 files with large embedded WAV/FLAC original songs (up to 150 MiB).
app.config['MAX_CONTENT_LENGTH'] = 150 * 1024 * 1024
CORS(app, resources={r'/api/*': {'origins': [
    'http://localhost:5173', 'http://127.0.0.1:5173',
    'http://localhost', 'https://localhost', 'capacitor://localhost',
]}})

GM_NAMES = '''Acoustic Grand Piano|Bright Acoustic Piano|Electric Grand Piano|Honky-tonk Piano|Electric Piano 1|Electric Piano 2|Harpsichord|Clavinet|Celesta|Glockenspiel|Music Box|Vibraphone|Marimba|Xylophone|Tubular Bells|Dulcimer|Drawbar Organ|Percussive Organ|Rock Organ|Church Organ|Reed Organ|Accordion|Harmonica|Tango Accordion|Acoustic Guitar (nylon)|Acoustic Guitar (steel)|Electric Guitar (jazz)|Electric Guitar (clean)|Electric Guitar (muted)|Overdriven Guitar|Distortion Guitar|Guitar Harmonics|Acoustic Bass|Electric Bass (finger)|Electric Bass (pick)|Fretless Bass|Slap Bass 1|Slap Bass 2|Synth Bass 1|Synth Bass 2|Violin|Viola|Cello|Contrabass|Tremolo Strings|Pizzicato Strings|Orchestral Harp|Timpani|String Ensemble 1|String Ensemble 2|SynthStrings 1|SynthStrings 2|Choir Aahs|Voice Oohs|Synth Voice|Orchestra Hit|Trumpet|Trombone|Tuba|Muted Trumpet|French Horn|Brass Section|SynthBrass 1|SynthBrass 2|Soprano Sax|Alto Sax|Tenor Sax|Baritone Sax|Oboe|English Horn|Bassoon|Clarinet|Piccolo|Flute|Recorder|Pan Flute|Blown Bottle|Shakuhachi|Whistle|Ocarina|Lead 1 (square)|Lead 2 (sawtooth)|Lead 3 (calliope)|Lead 4 (chiff)|Lead 5 (charang)|Lead 6 (voice)|Lead 7 (fifths)|Lead 8 (bass + lead)|Pad 1 (new age)|Pad 2 (warm)|Pad 3 (polysynth)|Pad 4 (choir)|Pad 5 (bowed)|Pad 6 (metallic)|Pad 7 (halo)|Pad 8 (sweep)|FX 1 (rain)|FX 2 (soundtrack)|FX 3 (crystal)|FX 4 (atmosphere)|FX 5 (brightness)|FX 6 (goblins)|FX 7 (echoes)|FX 8 (sci-fi)|Sitar|Banjo|Shamisen|Koto|Kalimba|Bag pipe|Fiddle|Shanai|Tinkle Bell|Agogo|Steel Drums|Woodblock|Taiko Drum|Melodic Tom|Synth Drum|Reverse Cymbal|Guitar Fret Noise|Breath Noise|Seashore|Bird Tweet|Telephone Ring|Helicopter|Applause|Gunshot'''.split('|')


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object')
    return data


def _text_fields(data, *fields):
    for field in fields:
        if field in data and not isinstance(data[field], str):
            raise ValueError(f'Invalid {field}')


def _check_effect(item):
    effect = item.get('effect', {})
    if not isinstance(effect, dict):
        raise ValueError('Effects must be an object')
    bend = effect.get('bend')
    if bend is not None and (not isinstance(bend, dict) or type(bend.get('semitones')) not in (int, float)
                             or not -24 <= bend['semitones'] <= 24):
        raise ValueError('Invalid bend')
    if bend and 'points' in bend:
        points = bend['points']
        if not isinstance(points, list) or any(
            not isinstance(p, dict) or type(p.get('offset')) not in (int, float)
            or not 0 <= p['offset'] <= 1 or type(p.get('semitones')) not in (int, float)
            or not -24 <= p['semitones'] <= 24 for p in points
        ):
            raise ValueError('Invalid bend points')
    for field in ('slide', 'harmonic', 'stroke'):
        if effect.get(field) is not None and not isinstance(effect[field], str):
            raise ValueError(f'Invalid {field}')


def _score(data):
    score = data.get('score', data)
    if not isinstance(score, dict) or not isinstance(score.get('meta'), dict):
        raise ValueError('A valid score with tracks and measures is required')
    tracks, headers, meta = score.get('tracks'), score.get('measures'), score['meta']
    if not isinstance(tracks, list) or not tracks or not isinstance(headers, list) or not headers:
        raise ValueError('A score needs at least one track and bar')
    if not isinstance(meta.get('title'), str) or not _meter(meta.get('timeSignature')):
        raise ValueError('Score title and meter are required')
    # JSON clients can send integral values as e.g. 31.0. Retain the int
    # returned by _number for list indices, bit masks and notation output.
    meta['tempo'] = _number(meta.get('tempo'), 'Tempo', 1, 1000)
    meta['keySignature'] = _key(meta.get('keySignature'))
    meta['timeSignature'] = dict(zip(('num', 'den'), _meter(meta['timeSignature'])))
    _text_fields(meta, 'artist', 'album', 'subtitle', 'tab', 'comments', 'copyright', 'instructions')
    for header in headers:
        if not isinstance(header, dict):
            raise ValueError('Invalid measure header')
        if 'timeSignature' in header:
            header['timeSignature'] = dict(zip(('num', 'den'), _meter(header['timeSignature'])))
        if 'repeatClose' in header:
            header['repeatClose'] = _number(header['repeatClose'], 'Repeat count', 0, 127)
        if 'repeatAlternative' in header:
            header['repeatAlternative'] = _number(header['repeatAlternative'], 'Ending mask', 0, 255)
        if 'tempo' in header:
            header['tempo'] = _number(header['tempo'], 'Bar tempo', 1, 1000)
        if 'tempoChanges' in header:
            changes = header['tempoChanges']
            if not isinstance(changes, list):
                raise ValueError('Tempo changes must be an array')
            for change in changes:
                if (not isinstance(change, dict) or type(change.get('position')) not in (int, float)
                        or not 0 <= change['position'] <= 1 or not isinstance(change.get('linear', False), bool)):
                    raise ValueError('Invalid tempo change')
                change['bpm'] = _number(change.get('bpm'), 'Tempo change', 1, 1000)
        if 'keySignature' in header:
            header['keySignature'] = _key(header['keySignature'])
        if 'marker' in header and (not isinstance(header['marker'], dict) or
                                   not isinstance(header['marker'].get('title'), str)):
            raise ValueError('Invalid rehearsal marker')
    for track in tracks:
        if not isinstance(track, dict) or not isinstance(track.get('name'), str):
            raise ValueError('Invalid track')
        if not isinstance(track.get('measures'), list) or len(track['measures']) != len(headers):
            raise ValueError('Each track must have the same number of bars as the score')
        if not isinstance(track.get('tuning'), list) or len(track['tuning']) > 16:
            raise ValueError('Track tuning must be an array of up to 16 pitches')
        for field, default, limit in (('pan', 64, 127), ('volume', 100, 127), ('channel', 0, 15),
                                      ('instrument', 0, 127), ('capo', 0, 127), ('fretCount', 24, 127)):
            track[field] = _number(track.get(field, default), field, 0, limit)
        if 'jianpuBaseOctave' in track:
            track['jianpuBaseOctave'] = _number(track['jianpuBaseOctave'], 'Base octave', -1, 9)
        track['tuning'] = [_number(pitch, 'Open string pitch', 0, 127) for pitch in track['tuning']]
        for bar in track['measures']:
            if not isinstance(bar, dict) or not isinstance(bar.get('beats'), list):
                raise ValueError('Invalid beats in track')
            for beat in bar['beats']:
                if not isinstance(beat, dict) or not isinstance(beat.get('notes'), list):
                    raise ValueError('Invalid beat')
                dur = beat.get('duration')
                _check_effect(beat)
                for field in ('chord', 'text', 'lyrics'):
                    if field in beat and not isinstance(beat[field], str):
                        raise ValueError(f'Invalid beat {field}')
                if (not isinstance(dur, dict) or type(dur.get('value')) not in (int, float)
                        or dur['value'] not in (1, 2, 4, 8, 16, 32, 64, 128)):
                    raise ValueError('Invalid note duration')
                dur['value'] = int(dur['value'])
                if dur.get('tuplet') is not None:
                    if not isinstance(dur['tuplet'], dict):
                        raise ValueError('Invalid tuplet')
                    for field in ('enters', 'times'):
                        dur['tuplet'][field] = _number(dur['tuplet'].get(field), 'Tuplet ratio', 1, 128)
                if 'tempo' in beat:
                    beat['tempo'] = _number(beat['tempo'], 'Beat tempo', 1, 1000)
                for note in beat['notes']:
                    if not isinstance(note, dict):
                        raise ValueError('Invalid note')
                    note['midi'] = _number(note.get('midi'), 'Pitch', 0, 127)
                    note['string'] = _number(note.get('string'), 'String', 1, 128)
                    note['fret'] = _number(note.get('fret'), 'Fret', 0, 127)
                    if 'velocity' in note:
                        note['velocity'] = _number(note['velocity'], 'Velocity', 1, 127)
                    _check_effect(note)
    bt = score.get('backingTrack')
    if bt is not None:
        if not isinstance(bt, dict):
            raise ValueError('Invalid backing track')
        _text_fields(bt, 'id', 'name', 'originalName', 'mimeType', 'source', 'audioUrl')
        bt['volume'] = _number(bt.get('volume', 100), 'Backing track volume', 0, 127)
        bt['pan'] = _number(bt.get('pan', 64), 'Backing track pan', 0, 127)
        if 'framePadding' in bt:
            bt['framePadding'] = _number(bt['framePadding'], 'Frame padding', -44100 * 3600, 44100 * 3600)
        if 'semitones' in bt:
            bt['semitones'] = _number(bt['semitones'], 'Backing semitones', -24, 24)
        if 'cents' in bt:
            bt['cents'] = _number(bt['cents'], 'Backing cents', -100, 100)
        if 'sampleRate' in bt:
            bt['sampleRate'] = _number(bt['sampleRate'], 'Sample rate', 8000, 192000)
        if 'syncPoints' in bt:
            pts = bt['syncPoints']
            if not isinstance(pts, list):
                raise ValueError('Sync points must be an array')
            for sp in pts:
                if (not isinstance(sp, dict)
                        or type(sp.get('position', 0)) not in (int, float)
                        or not 0 <= sp.get('position', 0) <= 1
                        or type(sp.get('modifiedTempo')) not in (int, float)
                        or not math.isfinite(sp['modifiedTempo'])
                        or not 1 <= sp['modifiedTempo'] <= 1000):
                    raise ValueError('Invalid sync point')
                sp['bar'] = _number(sp.get('bar', 0), 'Sync point bar', 0, max(0, len(headers) - 1))
                sp['frameOffset'] = _number(sp.get('frameOffset', 0), 'Sync point frame offset', -44100 * 36000, 44100 * 36000)
    return score


def _number(value, name, low, high):
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value) or value != int(value):
        raise ValueError(f'{name} must be an integer between {low} and {high}')
    return int(value)


def _key(value):
    if isinstance(value, str):
        value = value.strip().replace('♯', '#').replace('♭', 'b')
    if not isinstance(value, str) or value not in KEY_SIGNATURES and value not in JIANPU_KEY_TO_NAME:
        raise ValueError('Unknown key signature')
    return JIANPU_KEY_TO_NAME.get(value, value)


def _preset(data):
    key = data.get('presetKey', data.get('preset', 'bass_4_std'))
    if not isinstance(key, str) or key not in TUNING_PRESETS:
        raise ValueError('Unknown instrument preset')
    return key


def _meter(value):
    if value is None:
        return None
    if isinstance(value, dict):
        value = (value.get('num'), value.get('den'))
    elif isinstance(value, str):
        value = value.split('/')
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError('Time signature must be a numerator and denominator')
    n, d = (_number(int(v) if isinstance(v, str) else v, 'Time signature', 1, 64) for v in value)
    if not 1 <= n <= 64 or d not in (1, 2, 4, 8, 16, 32, 64):
        raise ValueError('Unsupported time signature')
    return n, d


def _attachment(raw, extension, title='score', mimetype='application/octet-stream'):
    safe = ''.join(c for c in str(title) if c not in '\\/:*?"<>|\r\n').strip()[:100] or 'score'
    return send_file(io.BytesIO(raw), mimetype=mimetype, as_attachment=True, download_name=f'{safe}.{extension}')


def _remove_session(session_id):
    entry = _sessions.pop(session_id, None)
    if entry:
        entry[0].unlink(missing_ok=True)


def _expire_sessions():
    for token, (_, _, stamp) in list(_sessions.items()):
        if monotonic() - stamp > _SESSION_TIMEOUT:
            _remove_session(token)


@contextmanager
def _session(session_id):
    # PyMuPDF must not be used concurrently by multiple Flask request threads.
    # Lock the lifetime of a render/parse too, so close cannot race the reader.
    with _pdf_lock:
        _expire_sessions()
        entry = _sessions.get(session_id)
        if not entry or not entry[0].is_file():
            raise ValueError('PDF session expired. Please upload the PDF again.')
        path, pages, _ = entry
        _sessions[session_id] = path, pages, monotonic()
        yield path, pages


@app.errorhandler(Exception)
def handle_error(exc):
    if isinstance(exc, HTTPException):
        return jsonify(error=exc.description), exc.code
    if isinstance(exc, (ValueError, KeyError, IndexError, TypeError, OverflowError)):
        return jsonify(error=str(exc) or 'Invalid request'), 400
    app.logger.exception('Request failed')
    return jsonify(error='Bass Pro could not complete the request. See the server log.'), 500


@app.get('/api/health')
def health():
    return jsonify(status='ok', service='Bass Pro', edition=os.environ.get('BASSPRO_DEFAULT_EDITION', 'studio'))


@app.get('/api/presets')
def presets():
    return jsonify(tuningPresets=TUNING_PRESETS, keySignatures=KEY_SIGNATURES,
                   jianpuExamples=JIANPU_EXAMPLES,
                   gmInstruments=[{'program': i, 'name': name} for i, name in enumerate(GM_NAMES)])


@app.get('/api/demo')
def demo():
    return jsonify(create_demo_score())


@app.post('/api/score/new')
def new_score():
    d = _body()
    _text_fields(d, 'title')
    bars = _number(d.get('bars', 4), 'Bars', 1, 1000)
    tempo = _number(d.get('tempo', 120), 'Tempo', 20, 400)
    return jsonify(create_empty_score(title=d.get('title') or 'Untitled',
                   preset_key=_preset(d), bars=bars,
                   tempo=tempo, time_sig=_meter(d.get('timeSignature', d.get('timeSig'))) or (4, 4),
                   key_sig=_key(d.get('keySignature', d.get('key', 'CMajor')))))


@app.post('/api/score/open')
def open_score():
    started = perf_counter()
    upload = request.files.get('file')
    if upload is None or not upload.filename:
        raise ValueError('Choose a score file')
    filename = upload.filename
    ext = Path(filename).suffix.lower()
    # Werkzeug spools large uploads to disk. ZipFile can seek directly on
    # that stream, and the GP reader limits the one member it decompresses.
    if ext == '.gp':
        # FileStorage also supplies seekable() on Python 3.10 spooled files.
        raw = upload
    else:
        raw = upload.read()
        if not raw:
            raise ValueError('The uploaded score is empty')
    if ext == '.mxl':
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                if sum(i.file_size for i in archive.infolist()) > 128 * 1024 * 1024:
                    raise ValueError('The uncompressed score exceeds 128 MB')
        except zipfile.BadZipFile as exc:
            raise ValueError('Invalid score archive') from exc
    uploaded = perf_counter()
    if ext in ('.gp3', '.gp4', '.gp5', '.gpx', '.gp'):
        sink = _audio_store.store_stream if ext == '.gp' else None
        score = read_gtp(raw, filename=filename, encoding=request.form.get('encoding') or None, audio_sink=sink)
    elif ext in ('.mid', '.midi', '.xml', '.musicxml', '.mxl'):
        score = import_music_file(raw, filename)
    elif ext == '.json':
        data = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(data, dict):
            raise ValueError('Expected a JSON score object')
        score = data
    else:
        raise ValueError('Unsupported score format')
    parsed = perf_counter()
    payload = app.json.dumps(_score(score), separators=(',', ':'), allow_nan=False).encode('utf-8')
    serialized = perf_counter()
    compress = len(payload) >= 4096 and request.accept_encodings['gzip'] > 0
    if compress:
        payload = gzip.compress(payload, compresslevel=1, mtime=0)
    response = app.response_class(payload, mimetype='application/json')
    response.vary.add('Accept-Encoding')
    if compress:
        response.headers['Content-Encoding'] = 'gzip'
    response.headers['Server-Timing'] = ', '.join(
        f'{name};dur={(end-begin)*1000:.2f}' for name, begin, end in (
            ('upload', started, uploaded), ('parse', uploaded, parsed),
            ('validate-json', parsed, serialized), ('encode', serialized, perf_counter())))
    return response


@app.post('/api/score/export')
def export_score():
    d = _body()
    score = _score(d)
    fmt = str(d.get('format', 'gp5')).lower().lstrip('.')
    title = score.get('meta', {}).get('title', 'score')
    if fmt in ('gp3', 'gp4', 'gp5'):
        versions = {'gp3': (3, 0, 0), 'gp4': (4, 0, 0), 'gp5': (5, 1, 0)}
        raw, _ = write_gtp(score, version=versions[fmt], encoding=d.get('encoding') or None)
        return _attachment(raw, fmt, title)
    if fmt in ('mid', 'midi'):
        return _attachment(export_midi_bytes(score), 'mid', title, 'audio/midi')
    if fmt in ('xml', 'musicxml'):
        return _attachment(export_musicxml_bytes(score), 'musicxml', title, 'application/vnd.recordare.musicxml+xml')
    if fmt in ('jianpu', 'txt'):
        index = _number(d.get('trackIndex', 0), 'Track index', 0, len(score['tracks'])-1)
        key = _key(d['targetKey']) if d.get('targetKey') else None
        return _attachment(track_to_jianpu_text(score, index, key).encode('utf-8'), 'txt', title, 'text/plain')
    if fmt == 'json':
        return _attachment(json.dumps(score, ensure_ascii=False, indent=2).encode('utf-8'), 'json', title, 'application/json')
    raise ValueError('Unsupported export format')


@app.post('/api/score/refinger')
def refinger():
    d = _body()
    score = copy.deepcopy(_score(d))
    idx = _number(d.get('trackIndex', 0), 'Track index', 0, len(score['tracks'])-1)
    tuning = d.get('tuning')
    if tuning is not None and (not isinstance(tuning, list) or not 1 <= len(tuning) <= 8 or any(type(n) is not int or not 0 <= n <= 127 for n in tuning)):
        raise ValueError('Tuning must contain 1–8 MIDI pitches')
    score['tracks'][idx] = refinger_track(score['tracks'][idx], tuning)
    return jsonify(score)


@app.post('/api/score/transpose')
def transpose():
    d = _body()
    score = _score(d)
    semitones = _number(d.get('semitones', 0), 'Semitones', -127, 127)
    new_key = _key(d['newKey']) if d.get('newKey') is not None else None
    if 'trackIndex' not in d:
        return jsonify(transpose_score(score, semitones, new_key))
    idx = _number(d['trackIndex'], 'Track index', 0, len(score['tracks'])-1)
    single = copy.deepcopy(score)
    single['tracks'] = [single['tracks'][idx]]
    changed = transpose_score(single, semitones, new_key)
    result = copy.deepcopy(score)
    result['tracks'][idx] = changed['tracks'][0]
    return jsonify(result)


@app.post('/api/jianpu/to-score')
def jianpu_to_score():
    d = _body()
    _text_fields(d, 'title', 'artist')
    if not isinstance(d.get('text'), str) or not d['text'].strip():
        raise ValueError('Enter Jianpu notation')
    if d.get('key') or d.get('keySignature'):
        _key(d.get('key') or d.get('keySignature'))
    if d.get('tempo') is not None:
        _number(d['tempo'], 'Tempo', 1, 1000)
    if d.get('baseOctave') is not None:
        _number(d['baseOctave'], 'Octave', -1, 9)
    return jsonify(parse_jianpu_text(d['text'], key_str=d.get('key') or d.get('keySignature'),
                   time_sig=_meter(d.get('timeSignature', d.get('timeSig'))), tempo=d.get('tempo'),
                   preset_key=_preset(d),
                   base_octave=d.get('baseOctave'), title=d.get('title', 'Jianpu Score'), artist=d.get('artist', '')))


@app.post('/api/jianpu/from-score')
def jianpu_from_score():
    d = _body()
    score = _score(d)
    index = _number(d.get('trackIndex', 0), 'Track index', 0, len(score['tracks'])-1)
    key = _key(d['targetKey']) if d.get('targetKey') else None
    return jsonify(text=track_to_jianpu_text(score, index, key))


@app.post('/api/pdf/analyze')
def pdf_analyze():
    from .pdf_engine import analyze_pdf
    upload = request.files.get('file')
    if upload is None or not upload.filename or Path(upload.filename).suffix.lower() != '.pdf':
        raise ValueError('Choose a PDF file')
    session_id = uuid.uuid4().hex
    path = RUNTIME / f'{session_id}.pdf'
    try:
        upload.save(path)
        with _pdf_lock:
            report = analyze_pdf(str(path))
            if not report.get('pages'):
                raise ValueError('No pages found')
            _expire_sessions()
            while len(_sessions) >= _SESSION_LIMIT:
                _remove_session(min(_sessions, key=lambda k: _sessions[k][2]))
            _sessions[session_id] = path, report['pages'], monotonic()
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise ValueError(f'Cannot read PDF. {exc}') from exc
    return jsonify(sessionId=session_id, **report)


@app.delete('/api/pdf/session/<session_id>')
def close_pdf(session_id):
    with _pdf_lock:
        _remove_session(session_id)
    return '', 204


@app.post('/api/pdf/convert')
def pdf_convert():
    from .pdf_engine import convert_pdf
    d = _body()
    overrides = d.get('overrides', {})
    if not isinstance(overrides, dict):
        raise ValueError('Overrides must be an object')
    _text_fields(overrides, 'title', 'artist', 'subtitle', 'tab', 'encoding', 'instrumentName', 'trackName')
    if not isinstance(d.get('verify', True), bool) or not isinstance(overrides.get('ocr', False), bool):
        raise ValueError('Verification and OCR flags must be boolean')
    if overrides.get('instrument') is not None:
        overrides['instrument'] = _number(overrides['instrument'], 'Instrument', 0, 127)
    if overrides.get('tempo') is not None:
        _number(overrides['tempo'], 'Tempo', 1, 1000)
    if 'keySignature' in overrides or 'key' in overrides:
        overrides['keySignature'] = _key(overrides.get('keySignature', overrides.get('key')))
    if 'preset' in overrides or 'presetKey' in overrides:
        _preset(overrides)
    _meter(overrides.get('timeSignature', overrides.get('meter')))
    with _session(d.get('sessionId')) as (path, _):
        score, report = convert_pdf(str(path), overrides=overrides, verify=d.get('verify', True))
    # In particular, a legal open string plus the printed fret can exceed
    # MIDI 127. Do not hand the editor a project it cannot save or reopen.
    return jsonify(score=_score(score), report=report)


@app.get('/api/audio/<audio_id>')
def stream_audio(audio_id):
    try:
        path, mime, filename = _audio_store.resolve(audio_id)
    except FileNotFoundError:
        return jsonify(error='音频轨不存在或已过期，请重新导入音频或曲谱。'), 404
    resp = send_file(path, mimetype=mime, conditional=True, download_name=filename)
    resp.headers['Accept-Ranges'] = 'bytes'
    resp.cache_control.private = True
    resp.cache_control.max_age = 3600
    return resp


@app.post('/api/audio/upload')
def upload_audio():
    upload = request.files.get('file')
    if upload is None or not upload.filename:
        raise ValueError('请选择音频文件')
    ext = Path(upload.filename).suffix.lower()
    if ext and ext not in ALLOWED_AUDIO_EXTS:
        raise ValueError('仅支持 MP3、WAV、FLAC、OGG、M4A、AAC 或 WebM 音频文件')
    stored = _audio_store.store_stream(upload.stream, filename=upload.filename)
    return jsonify(
        id=stored['id'],
        audioUrl=stored['audioUrl'],
        name=Path(upload.filename).name,
        originalName=Path(upload.filename).name,
        mimeType=stored['mimeType'],
        size=stored['size'],
        hasAudio=True,
        missing=False,
        source='local',
    )


@app.get('/api/pdf/preview/<session_id>/<int:page_index>')
def pdf_preview(session_id, page_index):
    from .pdf_engine import render_page_png
    with _session(session_id) as (path, pages):
        if page_index >= pages:
            raise ValueError('Page outside the document')
        raw = render_page_png(str(path), page_index)
    response = send_file(io.BytesIO(raw), mimetype='image/png')
    response.cache_control.no_store = True
    return response


@app.get('/live')
@app.get('/live/')
def live():
    return send_from_directory(DIST, 'live.html')


@app.get('/')
@app.get('/<path:path>')
def spa(path=''):
    if not path and os.environ.get('BASSPRO_DEFAULT_EDITION') == 'live':
        return live()
    target = safe_join(str(DIST), path)
    if path == 'api' or path.startswith('api/') or target is None:
        return jsonify(error='Not found'), 404
    if path and Path(target).is_file():
        return send_from_directory(DIST, path)
    if path.startswith('assets/') or Path(path).suffix in ('.js', '.css', '.svg', '.png', '.ico', '.map'):
        return 'Asset not found', 404
    if (DIST / 'index.html').is_file():
        return send_from_directory(DIST, 'index.html')
    return 'Frontend build not found. Run npm run build in frontend.', 503


@atexit.register
def _cleanup_sessions():
    for path, _, _ in list(_sessions.values()):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    _audio_store.clear()
