"""Opt-in, read-only GPIF inventory, integration benchmark and GP5 check."""
from collections import Counter
import gzip
import io
import json
from pathlib import Path
import sys
from time import perf_counter
import xml.etree.ElementTree as ET
import zipfile

import guitarpro as gp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.gtp_io import read_gtp, write_gtp
from backend.server import app

LIBRARY = Path.home() / 'Desktop' / '贝斯谱' / '轻音少女'
EXAMPLE = 'Cagayake Girls.gp'


def inventory(path):
    # GPIF is a reference graph. Reused Note and Beat definitions are counted
    # once for every playback occurrence in written order, across all staves.
    with zipfile.ZipFile(path) as archive, archive.open('Content/score.gpif') as xml:
        root = ET.parse(xml).getroot()
    for node in root.iter():
        node.tag = node.tag.split('}')[-1]

    def index(kind):
        return {node.get('id'): node for node in root.find(kind)}

    def refs(node, field):
        return [s for s in node.findtext(field, '').split() if s != '-1']

    bars, voices, beats, notes = map(index, ('Bars', 'Voices', 'Beats', 'Notes'))
    tracks = index('Tracks')
    ordered = [tracks[tid] for tid in refs(root.find('MasterTrack'), 'Tracks')] or list(tracks.values())
    assert len(ordered) == len(tracks)
    staves = [max(1, len(track.findall('Staves/Staff'))) for track in ordered]
    counts = [[] for _ in ordered]
    by_lane = Counter()
    midi = {nid: node.findtext("Properties/Property[@name='Midi']/Number") for nid, node in notes.items()}
    multiple = grace = 0
    for master in root.find('MasterBars'):
        ids = master.findtext('Bars').split()
        assert len(ids) == sum(staves), (path.name, len(ids), staves)
        start = 0
        for i, size in enumerate(staves):
            count = 0
            for staff, bar in enumerate(ids[start:start + size]):
                if bar == '-1':
                    continue
                lanes = refs(bars[bar], 'Voices')
                multiple += len(lanes) > 1
                for voice, lane in enumerate(bars[bar].findtext('Voices').split()):
                    if lane == '-1':
                        continue
                    for beat_id in refs(voices[lane], 'Beats'):
                        beat = beats[beat_id]
                        grace += beat.find('GraceNotes') is not None
                        for n in refs(beat, 'Notes'):
                            assert n in notes
                            by_lane[i, len(counts[i]), staff, voice, int(midi[n])] += 1
                            count += 1
            counts[i].append(count)
            start += size
    return counts, staves, multiple, len(notes), grace, by_lane


def verify_counts(score, expected):
    counts = []
    continuations = 0
    for t in score['tracks']:
        row = []
        for m in t['measures']:
            notes = [n for b in m['beats'] for n in b['notes']]
            assert all(0 <= n['midi'] <= 127 for n in notes)
            extra = sum(bool(n.get('continuation')) for n in notes)
            continuations += extra
            row.append(len(notes) - extra)
        counts.append(row)
    assert len(counts) == len(expected)
    assert all(len(row) == len(score['measures']) for row in counts)
    for i, (a, b) in enumerate(zip(counts, expected)):
        assert a == b, (i, [(m, x, y) for m, (x, y) in enumerate(zip(a, b), 1) if x != y][:10])
    return continuations


def pitches(bar):
    return [sorted(n['midi'] for n in b['notes']) for b in bar['beats']]


def verify_legacy(score, version):
    data, encoding = write_gtp(score, version=version)
    song = gp.parse(io.BytesIO(data), encoding=encoding)
    assert (len(song.tracks), len(song.measureHeaders)) == (6, 174)
    reopened = read_gtp(data, filename=f'roundtrip.gp{version[0]}', encoding=encoding)
    assert (len(reopened['tracks']), len(reopened['measures'])) == (6, 174)
    result = []
    graces = 0
    for t, decoded, restored in zip(score['tracks'], song.tracks, reopened['tracks']):
        assert len(decoded.measures) == 174
        count = 0
        for m, other in zip(t['measures'], decoded.measures):
            before = Counter(n['midi'] for beat in m['beats'] for n in beat['notes'])
            after = Counter()
            for v in other.voices:
                for b in v.beats:
                    for n in b.notes:
                        after[n.realValue] += 1
                        if n.effect.grace:
                            after[n.realValue - n.value + n.effect.grace.fret] += 1
                            graces += 1
            count += sum(after.values())
            assert before == after, (t['name'], m['number'], before - after, after - before)
            assert pitches(m) == pitches(restored['measures'][m['number'] - 1]), (t['name'], m['number'])
        result.append(count)
    print(f'GP{version[0]} {len(data):,} bytes, {encoding}, PyGuitarPro notes {result} incl. '
          f'{graces} native grace effects, per-bar and per-beat pitch comparisons passed')


def check(path, client):
    expected, staves, multiple, definitions, grace, by_lane = inventory(path)
    start = perf_counter()
    score = read_gtp(path)
    elapsed = (perf_counter() - start) * 1000
    extra = verify_counts(score, expected)
    actual = Counter()
    for i, t in enumerate(score['tracks']):
        for j, m in enumerate(t['measures']):
            for b in m['beats']:
                assert len({n['string'] for n in b['notes']}) == len(b['notes']), (t['name'], j + 1)
                for n in b['notes']:
                    if n.get('continuation'):
                        continue
                    actual[i, j, n.get('staff', 0), n.get('voice', 0), n['midi']] += 1
    assert actual == by_lane, ((actual - by_lane).most_common(3), (by_lane - actual).most_common(3))
    totals = list(map(sum, expected))
    assert sum('graceNotes' in b for t in score['tracks'] for m in t['measures'] for b in m['beats']) == grace
    start = perf_counter()
    with path.open('rb') as source:
        response = client.post('/api/score/open', data={'file': (source, path.name, 'application/octet-stream')},
                               headers={'Accept-Encoding': 'gzip'})
    api_ms = (perf_counter() - start) * 1000
    response.request.input_stream.close()
    assert response.status_code == 200, response.data[:300]
    assert response.headers['Content-Encoding'] == 'gzip'
    payload = gzip.decompress(response.data)
    assert verify_counts(json.loads(payload), expected) == extra
    print(f'{path.name}  {len(totals)} tracks  {len(score["measures"])} bars  {sum(totals)} notes  '
          f'{elapsed:.1f} ms  POST {api_ms:.1f} ms  {sum(staves)} staves  {multiple} polyphonic staff-bars  '
          f'{extra} split ties  {grace} grace beats', flush=True)
    if path.name == EXAMPLE:
        print(f'{definitions} unique Note definitions, raw references {totals}, imported counts identical')
        print(f'POST {len(payload):,} bytes -> {len(response.data):,} gzip. {response.headers["Server-Timing"]}')
        assert totals == [1272, 494, 3476, 3661, 961, 2379]
        assert [t['instrument'] for t in score['tracks']] == [40, 81, 29, 30, 33, 0]
        assert [t['channel'] for t in score['tracks']] == [15, 11, 0, 1, 8, 9]
        assert not extra
        for version in ((5, 1, 0), (4, 0, 0), (3, 0, 0)):
            verify_legacy(score, version)


if __name__ == '__main__':
    client = app.test_client()
    client.get('/api/health')
    files = sorted(LIBRARY.glob('*.gp'))
    assert len(files) == 16 and any(p.name == EXAMPLE for p in files)
    failures = []
    for path in files:
        try:
            check(path, client)
        except Exception as exc:
            failures.append((path.name, repr(exc)))
            print('FAIL', path.name, repr(exc)[:350], flush=True)
    print(f'Passed {len(files)-len(failures)}/{len(files)}')
    if failures:
        raise SystemExit(1)
