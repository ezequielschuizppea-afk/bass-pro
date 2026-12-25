"""Analyze PDF exports and build a canonical multitrack score in memory."""
import re
from collections import defaultdict
from .extract import extract, has_music_font, render_page_png_bytes
from .geometry import all_systems, tab_notes
from . import gp5_parser, gp7_parser, rhythm, vector, staff_parser, jianpu_parser
from ..score_model import (create_empty_score, new_id, default_clef_for_tuning,
                           duration_to_quarters, meter_quarters, split_duration,
                           rest_beats, KEY_SIGNATURES, TUNING_PRESETS)
from ..gtp_io import write_gtp, read_gtp


def render_page_png(path, page_index=0):
    return render_page_png_bytes(path, page_index)


def _dialect(data):
    layouts = [(page, s) for page in data['pages'] for s in all_systems(page)]
    systems = [s for _, s in layouts]
    has_tab = any(s['tab'] and tab_notes(page, s, s['segs'][0][0], s['segs'][-1][1])
                  for page, s in layouts)
    if (not any(s['staff'] and s['tab'] for s in systems) and
            jianpu_parser.looks_like_jianpu(data, require_key=bool(systems))):
        return 'jianpu'
    if has_tab:
        return 'gp5' if has_music_font(data) else 'gp7'
    if any(s['staff'] for s in systems):
        return 'staff'
    return 'scanned' if data['has_images'] else 'unknown'


def _meter(value):
    if isinstance(value, str):
        match = re.fullmatch(r'\s*(\d+)\s*/\s*(\d+)\s*', value)
        value = match.groups() if match else None
    if isinstance(value, (list, tuple)) and len(value)==2:
        value = {'num':value[0], 'den':value[1]}
    if not isinstance(value, dict) or not {'num','den'} <= value.keys():
        raise ValueError('Expected a time signature such as 6/8.')
    n, d = int(value['num']), int(value['den'])
    if not 1 <= n <= 32 or d not in (1, 2, 4, 8, 16, 32):
        raise ValueError('Invalid time signature.')
    return {'num':n, 'den':d}


def _read(data, paths, dialect):
    if dialect=='staff':
        rows = vector.read_rows(data, paths, dialect)
        if not any(e['k']=='n' for row in rows for e in row['ev']) and not any(
                r.get('multiRest',0) > 1 for r in rows):
            raise ValueError('No supported noteheads found in the five-line staff. '
                             'Use a vector export with SMuFL glyphs or visible note outlines.')
        cfg = vector.metadata(data, rows, dialect)
        if any(p.get('music') for p in data['pages']):
            staff_parser.part_defaults(data,rows,cfg)
        return rows, cfg
    parser = gp5_parser if dialect=='gp5' else gp7_parser
    rows = parser.parse_bars(data, paths)
    if not rows:
        raise ValueError('No recognizable TAB systems found.')
    if not any(r['tn'] for r in rows):
        raise ValueError('TAB frets are missing or outlined. Use a PDF with selectable fret numbers.')
    return rows, parser.guess(data, rows, paths)


def _printed(row):
    if row['strings']:
        return len(row['tn'])
    return sum(len(e['heads']) for e in staff_parser.expanded_events(row))


def analyze_pdf(path):
    data, paths = extract(path)
    dialect = _dialect(data)
    report = {'dialect':dialect, 'pages':len(data['pages']), 'pageCount':len(data['pages']),
              'hasImages':data['has_images'], 'metadata':data['meta'], 'warnings':[]}
    try:
        if dialect in ('gp5', 'gp7', 'staff'):
            rows, cfg = _read(data, paths, dialect)
            report.update(bars=max(r['num'] for r in rows), notes=sum(map(_printed, rows)),
                          tracks=len(cfg['presets']), title=cfg['title'], key=cfg['key'], tempo=cfg['tempo'],
                          tuning=cfg['tuning'], strings=len(cfg['tuning']), instrument=cfg['trackName'],
                          meter=rows[0].get('timeSignature', {'num':4,'den':4}))
        elif dialect=='jianpu':
            score, info = jianpu_parser.parse(data)
            report.update(bars=len(score['measures']), notes=info['notes'], title=score['meta']['title'],
                          key=score['meta']['keySignature'], tempo=score['meta']['tempo'],
                          meter=score['meta']['timeSignature'])
        elif dialect=='scanned':
            report['warnings'].append('Page images detected. Enable OCR for scanned numbered notation or TAB.')
        else:
            report['warnings'].append('No supported notation detected.')
    except ValueError as exc:
        report['warnings'].append(str(exc))
    return report


def _setup(rows, cfg, overrides):
    for field in ('title','artist','subtitle','tab','encoding'):
        if overrides.get(field):
            cfg[field] = str(overrides[field])
    if overrides.get('tempo') is not None:
        cfg['tempo'] = int(overrides['tempo'])
        if not 20 <= cfg['tempo'] <= 400:
            raise ValueError('Tempo must be 20–400 BPM.')
        cfg['tempos']['1'] = cfg['tempo']
    forced_key = overrides.get('keySignature') or overrides.get('key')
    key = forced_key or cfg['key']
    if key not in KEY_SIGNATURES:
        raise ValueError('Unknown key signature.')
    raw = overrides.get('timeSignature') or overrides.get('meter')
    forced = _meter(raw) if raw else None
    ts = forced or rows[0].get('timeSignature', {'num':4,'den':4})
    count = max(r['num'] for r in rows)
    if count*len(cfg['presets']) > 20000:
        raise ValueError('PDF has too many track measures for a single import.')
    score = create_empty_score(title=cfg['title'], bars=count, tempo=cfg['tempo'],
                               key_sig=key, time_sig=(ts['num'],ts['den']))
    score['meta'].update({k:cfg[k] for k in ('artist','subtitle','tab','encoding')})
    score['tracks'] = []
    by_num = defaultdict(list)
    for r in rows:
        by_num[r['num']].append(r)
    for header in score['measures']:
        number = str(header['number'])
        header.pop('marker', None)
        if number in cfg['sections']:
            header['marker'] = dict(title=cfg['sections'][number], color='#38bdf8')
        if number in cfg['tempos']:
            header['tempo'] = cfg['tempos'][number]
        current = by_num[header['number']]
        for r in current:
            ts = forced or r.get('timeSignature', ts)
            key = forced_key or r.get('key', key)
            for field in ('repeatOpen','repeatClose'):
                if field in r:
                    header[field] = r[field]
        header.update(timeSignature=ts, keySignature=key)
        for r in current:
            r['meter'] = meter_quarters(ts)
    return score


def _track(rows, headers, preset, overrides, index):
    preset = overrides.get('presetKey') or overrides.get('preset') or preset
    if preset not in TUNING_PRESETS or preset == 'drums':
        raise ValueError('Choose a pitched instrument for notation import.')
    tr = create_empty_score(preset_key=preset, bars=1)['tracks'][0]
    if not rows[0]['strings']:
        tr['clef'] = rows[0]['clef'] or 'treble'
        if not (overrides.get('presetKey') or overrides.get('preset') or overrides.get('tuning')):
            tr.update(rows[0].get('part', {}))
    tr['channel'] = (index + (index >= 9)) % 16
    tr['measures'] = [{'number':h['number'], 'beats':[]} for h in headers]
    custom = overrides.get('tuning')
    if custom is not None:
        if not isinstance(custom,list) or not 1 <= len(custom) <= 8 or any(
                type(n) is not int or not 0 <= n <= 127 for n in custom):
            raise ValueError('Tuning must contain 1–8 MIDI pitches.')
        tr.update(tuning=list(custom), clef=default_clef_for_tuning(custom))
    if rows[0]['strings'] and len(tr['tuning']) != rows[0]['strings']:
        raise ValueError(f"Track {index+1} has {rows[0]['strings']} strings. Select a matching tuning.")
    if overrides.get('instrument') is not None:
        tr['instrument'] = int(overrides['instrument'])
    tr['name'] = overrides.get('instrumentName') or overrides.get('trackName') or tr['name']
    return tr


def _notes(ev, track, previous, warn):
    if ev['k']=='r':
        return []
    old = previous['notes'] if previous else []
    linked = 'arcFrom' in ev and (ev['arcFrom'] is None or
                               previous and ev['arcFrom']==previous['x'])
    notes = []
    for tab in ev.get('tabs',[]):
        string, fret = tab['string'], tab['fret']
        midi = track['tuning'][string-1]+fret if track['tuning'] else fret
        pitch = tab.get('midi', midi)
        if pitch != midi:
            warn(f'Pitch {pitch} is outside the selected tuning. Choose a different instrument.')
        if track['tuning'] and fret > track['fretCount']:
            track['fretCount'] = fret
        kind = 'dead' if tab.get('dead') else 'ghost' if tab.get('ghost') else 'normal'
        effect = {**ev.get('effect',{}), **tab.get('effect',{})}
        if kind != 'normal':
            effect[kind] = True
        if linked:
            origin = next((n for n in old if n['string']==string), None)
            if origin and origin['fret']==fret:
                kind = 'tie'
            elif origin and not origin['effect'].get('slide'):
                origin['effect']['hammer'] = True
        elif ev.get('tieCandidate') and len(old)==1 and old[0]['midi']==pitch:
            string, fret, kind = old[0]['string'], old[0]['fret'], 'tie'
        notes.append(dict(string=string, fret=fret, midi=pitch, velocity=95, type=kind, effect=effect))
        if 'staffStep' in tab:
            notes[-1]['staffStep'] = tab['staffStep']
        if pitch != midi:
            notes[-1]['unplayable'] = True
    # A tie can sustain only part of a chord. GP omits those printed frets.
    # Compare written positions in half-spaces to survive system/page changes.
    if linked and previous and len(ev['positions']) > len(notes):
        occupied = {n['string'] for n in notes}
        for pos, n in previous['positioned']:
            if pos in ev['positions'] and n['string'] not in occupied:
                notes.append(dict(n, type='tie', effect={}))
                occupied.add(n['string'])
    if not notes:
        warn('Unmatched notehead. Check this rest against the printed staff.')
    return notes


def _populate(rows, score, tr, fixes, warnings):
    previous = None
    last = 0
    for idx, row in rows:
        bar = row['num']
        if bar != last+1 or not row['ev']:
            previous = None
        last = bar
        def warn(message):
            row.setdefault('issues',[]).append(message)
            warnings.append(dict(bar=bar, track=row['track'], message=message))

        beats = tr['measures'][bar-1]['beats']
        values = fixes.get(idx, [e['dur'] for e in row['ev']])
        durations = iter(values)
        for ev in staff_parser.expanded_events(row):
            q = ev['dur'] if ev.get('grace') else next(durations)
            ev['positions'] = sorted(round(2*(h['y']-row['staff'][0])/row['step']) for h in ev['heads'])
            notes = _notes(ev, tr, previous, warn)
            for i, duration in enumerate(split_duration(q)):
                if i:
                    notes = [dict(n, type='tie', effect={}) for n in notes]
                beats.append(dict(id=new_id('b'), isRest=not notes, duration=duration, notes=notes))
                if ev.get('grace'):
                    beats[-1]['graceNotes'] = 'BeforeBeat'
            pitched = sorted(notes,key=lambda n:-n['midi'])
            previous = dict(x=ev['x'], notes=notes, positioned=list(zip(ev['positions'],pitched)))
    for m, h in zip(tr['measures'], score['measures']):
        if not m['beats']:
            m['beats'] = rest_beats(h['timeSignature'])


def convert_vector(data, paths, dialect, overrides):
    rows, cfg = _read(data, paths, dialect)
    score = _setup(rows, cfg, overrides)
    if dialect == 'staff':
        for row in rows:
            staff_parser.align_voices(row)
    fixes, repairs = rhythm.repair(rows)
    warnings = []
    by_track = defaultdict(list)
    for i,row in enumerate(rows):
        by_track[row['track']].append((i,row))
    for index, (track, refs) in enumerate(sorted(by_track.items())):
        group = [r for i,r in refs]
        tr = _track(group,score['measures'],cfg['presets'][track],overrides if index==0 else {},index)
        if not group[0]['strings']:
            staff_parser.assign(group, score['measures'], tr)
        _populate(refs,score,tr,fixes,warnings)
        score['tracks'].append(tr)

    diagnostics = []
    by_index = {r['index']:r for r in repairs}
    for i,row in enumerate(rows):
        item = by_index.get(i)
        inferred = sum(bool(e.get('uncertain')) for e in row['ev'])
        confidence = .9 if dialect!='staff' else .8
        if item:
            confidence -= .35 if item['status']=='repaired' else .55
        if inferred:
            confidence -= .23
        confidence -= len(row.get('issues', []))*.2
        diagnostics.append(dict(bar=row['num'], track=row['track'], page=row['page'],
            meter=row['meter'], events=len(row['ev']), notes=_printed(row),
            inferred=inferred, confidence=round(max(.05,confidence),2), rhythm=item))
    if any(e.get('polyphonic') for r in rows for e in r['ev']):
        warnings.append({'message':'Simultaneous voices share onsets. Check sustain lengths, grace notes and pickups.'})
    warnings.append({'message':'Compare inferred rhythms, effects, key signatures and ties with the source.'})
    tr = score['tracks'][0]
    meta = score['meta']
    report = dict(dialect=dialect, pages=len(data['pages']), bars=len(score['measures']),
        notes=sum(map(_printed,rows)), tracks=len(score['tracks']), title=meta['title'],
        key=meta['keySignature'], tempo=meta['tempo'], tempos=cfg['tempos'], sections=cfg['sections'],
        meter=meta['timeSignature'], tuning=tr['tuning'], strings=len(tr['tuning']),
        instrument=tr['name'], rhythmRepairs=repairs, repaired=repairs,
        unresolvedBars=sorted({r['bar'] for r in repairs if r['status']=='unresolved'}),
        confidence=round(sum(d['confidence'] for d in diagnostics)/len(diagnostics),3),
        barDiagnostics=diagnostics, warnings=warnings)
    return score, report


def _positions(beat):
    return sorted((n['string'],n['fret'],n.get('type','normal')) for n in beat.get('notes',[]))


def _effects(beat):
    keys = ('slide','hammer','vibrato','palmMute','harmonic','bend','letRing')
    return [(n['string'], {k:n['effect'][k] for k in keys if n.get('effect',{}).get(k)})
            for n in sorted(beat.get('notes',[]),key=lambda n:n['string'])]


def _verify(score):
    """Serialize GP5 bytes and re-read them with PyGuitarPro, in memory."""
    try:
        raw, encoding = write_gtp(score, version=(5,1,0))
        restored = read_gtp(raw,filename='roundtrip.gp5',encoding=encoding)
    except Exception as exc:
        return {'mismatches':None, 'details':[{'kind':'verification error','message':str(exc)}],
                'error':str(exc)}

    differences = []
    grace_fallbacks = []
    def compare(name, left, right, **where):
        if left != right:
            differences.append({'kind':name, **where})

    compare('track count',len(score['tracks']),len(restored['tracks']))
    compare('measure count',len(score['measures']),len(restored['measures']))
    for name in ('title','keySignature','tempo'):
        compare(name,score['meta'][name],restored['meta'][name])
    for mi,(a,b) in enumerate(zip(score['measures'],restored['measures']),1):
        for name in ('timeSignature','keySignature','tempo','repeatOpen','repeatClose','repeatAlternative'):
            if a.get(name):
                compare(name,a[name],b.get(name),bar=mi)
        compare('marker',a.get('marker',{}).get('title'),b.get('marker',{}).get('title'),bar=mi)
    for ti,(source,target) in enumerate(zip(score['tracks'],restored['tracks']),1):
        compare('tuning',source.get('tuning'),target.get('tuning'),track=ti)
        compare('track measure count',len(source['measures']),len(target['measures']),track=ti)
        for mi,(sm,tm) in enumerate(zip(source['measures'],target['measures']),1):
            compare('beat count',len(sm['beats']),len(tm['beats']),track=ti,bar=mi)
            for bi,(a,b) in enumerate(zip(sm['beats'],tm['beats']),1):
                where = dict(track=ti,bar=mi,beat=bi)
                if a.get('graceNotes') and not b.get('graceNotes'):
                    grace_fallbacks.append(where)
                compare('rest',bool(a.get('isRest')),bool(b.get('isRest')),**where)
                compare('beat duration',round(duration_to_quarters(a['duration']),5),
                        round(duration_to_quarters(b['duration']),5),**where)
                compare('notes',_positions(a),_positions(b),**where)
                compare('pitches', sorted(n['midi'] for n in a['notes']),
                        sorted(n['midi'] for n in b['notes']), **where)
                if a.get('tempo'):
                    compare('beat tempo', a['tempo'], b.get('tempo'), **where)
                compare('techniques',_effects(a),_effects(b),**where)
    def count(s):
        return sum(len(b.get('notes',[])) for t in s['tracks'] for m in t['measures'] for b in m['beats'])
    return dict(mismatches=len(differences), details=differences, expected=count(score),
                graceFallbacks=grace_fallbacks,
                notes=count(restored), bytes=len(raw), checks=[
                    'title, key and tempo', 'track and measure counts', 'meter and markers',
                    'tunings', 'beat counts', 'rest status', 'beat durations',
                    'string/fret/note type', 'MIDI pitch', 'techniques'])


def convert_pdf(path, overrides=None, verify=True):
    overrides = dict(overrides or {})
    if overrides.get('meter') or overrides.get('timeSignature'):
        overrides['timeSignature'] = _meter(overrides.get('timeSignature') or overrides['meter'])
    data, paths = extract(path)
    dialect = _dialect(data)
    if dialect in ('gp5','gp7','staff'):
        score, report = convert_vector(data, paths, dialect, overrides)
    elif dialect=='jianpu':
        score, report = jianpu_parser.parse(data,overrides)
    elif data['has_images'] and overrides.get('ocr'):
        from .ocr_fallback import parse
        score, report = parse(path,overrides)
    else:
        raise ValueError('Unsupported PDF. Enable OCR for scanned numbered notation or TAB or use a vector export.')
    if verify:
        result = _verify(score)
        report['verification'] = report['verified'] = result
        for fallback in result.get('graceFallbacks', []):
            report['warnings'].append(dict(**fallback,
                message='GP5 stores this grace as a regular beat. Check the bar duration.'))
    return score, report
