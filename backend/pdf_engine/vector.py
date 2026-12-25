"""Page-to-measure layout shared by SMuFL and outlined PDF exports."""
import re
from . import gp5_parser, gp7_parser
from .events import _effect, labels_and_arcs, link_tabs, time_events
from .geometry import all_systems, boundaries, text, text_runs, tab_notes, verticals
from ..score_model import FIFTHS_TO_KEY, TUNING_PRESETS, meter_quarters

TIME = re.compile(r'(?<!\d)(\d{1,2})\s*/\s*(1|2|4|8|16|32)(?!\d)')
TEMPO = re.compile(r'(?:=|bpm\s*:?|tempo\s*:?)\s*(\d{2,3})(?!\d)', re.I)


def _runs(page, system):
    step = system['step']
    return list(text_runs(c for c in page['chars']
                          if system['top']-11*step < c['y'] < system['bottom']+step
                          and c['cp'] < 0xE000))


def _signature(symbols, runs, system, left, first):
    step, top = system['step'], system['top']
    digits = []
    for s in symbols:
        if s['k']=='meter':
            return s['value']
        if s['k']=='digit':
            digits.append((s['x'],s['y'],str(s['value'])))
    for run in runs:
        x, y = run[0]['x'], run[0]['y']
        if not left-step <= x < first:
            continue
        content = text(run)
        match = TIME.search(content)
        if match and 1 <= int(match[1]) <= 32 and (y < top-step or
                system['staff'] and y < top+4.5*step):
            return int(match[1]), int(match[2])
        if content.isdecimal() and len(content) <= 2 and system['staff'] and top <= y < top+5*step:
            digits.append((x, y, content))
    for x, y, word in digits:
        if not left-step <= x <= first or y > top+2.2*step:
            continue
        for a, b, den in digits:
            if abs(a-x) < step and 1.2*step < b-y < 3*step and int(den) in (1,2,4,8,16,32):
                num = ''.join(s for u,v,s in sorted(digits) if abs(v-y)<step*.25 and abs(u-x)<2.2*step)
                if 1 <= int(num) <= 32:
                    return int(num), int(den)
    return None


def _bar_info(row, symbols, runs, system, first_in_system):
    step, top = system['step'], system['top']
    left, right = row['x']
    first = row['ev'][0]['x'] if row['ev'] else right
    meter = _signature(symbols, runs, system, left, first)
    if meter:
        row['timeSignature'] = dict(num=meter[0], den=meter[1])
    changes = [s for s in symbols if s['k']=='acc' and s['x'] < first-1.62*step]
    if changes and (first_in_system or any(s['x'] < left+step*4 for s in changes)):
        fifths = sum(s['alter'] for s in changes)
        if fifths in FIFTHS_TO_KEY:
            row['key'] = FIFTHS_TO_KEY[fifths]
            row['accidentals'] = [s for s in row['accidentals'] if s not in changes]
    for s in symbols:
        if s['k']=='repeatOpen':
            row['repeatOpen'] = True
        if s['k']=='repeatClose':
            row['repeatClose'] = 2
    for run in runs:
        label = text(run)
        x, y = run[0]['x'], run[0]['y']
        if not label or not left-step <= x < right-step:
            continue
        dy = (top-y)/step
        if not 0 < dy < 11:
            continue
        tempo = TEMPO.search(label)
        if tempo and 20 <= int(tempo[1]) <= 400:
            row['tempo'] = int(tempo[1])
        elif label.isdecimal() and len(label) <= 4:
            if dy < 1.65 and (run[0]['f'].startswith('TimesNewRoman') or
                              x < left+step*2 or (first_in_system and x < first)):
                row['printed'] = int(label)
            elif not row['ev'] and abs(x-(left+right)/2) < (right-left)*.2:
                row['multiRest'] = min(int(label), 128)
        elif (1.2 < dy < 6.9 and 1.6*step <= run[0]['sz'] < 3.05*step
              and not _effect(label) and not TIME.search(label) and '=' not in label
              and re.search(r'[A-Za-z\u3400-\u9fff]', label)):
            row['sec'].append(label)


def _system_rows(page, paths, system, dialect, pi, si):
    if dialect == 'staff' and system.get('glyphs'):
        from .staff_parser import lilypond_rows
        return lilypond_rows(page, paths, system, pi, si)
    syms = []
    if system['staff']:
        syms.extend(gp5_parser.symbols(page, system))
        if dialect != 'gp5' or not any(s['k']=='n' for s in syms):
            syms.extend(gp7_parser.symbols(paths, system))
    runs = _runs(page, system)
    step = system['step']
    tab_only = dialect == 'gp7' and not system['staff']
    if tab_only:
        syms, evs = gp7_parser.tab_events(page, paths, system)
    else:
        evs = time_events(page, paths, system, syms)
    stems = gp5_parser.stem_lines(evs, step) if dialect == 'gp5' else ()
    xs = boundaries(page, system, stems)
    labels = ' '.join(text(g) for g in runs if g[0]['x'] < xs[0]+2*step)
    records = []
    for bi, (a,b) in enumerate(zip(xs, xs[1:])):
        subset = [s for s in syms if a <= s['x'] < b]
        events = [e for e in evs if a <= e['x'] < b]
        onsets = [e['x'] for e in events if e['k']=='n'] if tab_only else ()
        frets = tab_notes(page, system, a, b, onsets) if system['tab'] else []
        link_tabs(events, frets, step)
        row = {'page': pi+1, 'sys': si, 'x': [a,b], 'ev': events, 'tn': frets, 'sec': [],
               'step':step, 'top':system['top'], 'staff':system['staff'],
               'strings':len(system['tab']), 'labels':labels,
               'clef':next((s['k'] for s in syms if s['k'] in ('bass','treble')), None),
               'accidentals':[s for s in subset if s['k']=='acc']}
        _bar_info(row, subset, runs, system, bi==0)
        records.append(row)
    labels_and_arcs(page, paths, system, [e for r in records for e in r['ev']], syms)
    if tab_only:
        gp7_parser.tab_articulations(records, paths, system)
    return records


def _joined(page, upper, lower):
    # Connected system barline across both staves, e.g. a grand staff.
    a, b = upper['system'], lower['system']
    if any(y <= a['top']+a['step'] and v >= b['top']-b['step'] and
           abs(x-a['segs'][0][0]) < 2*a['step'] for x,y,v,_ in verticals(page)):
        return True
    # Independent staff segments with identical printed measure numbers.
    r, s = upper['rows'][0], lower['rows'][0]
    if r.get('printed') and s.get('printed'):
        return r['printed']==s['printed']
    return r['strings'] != s['strings']


def _numbered_rows(rows):
    output = []
    for i, row in enumerate(rows):
        count = row.get('multiRest', 1)
        if i+1 < len(rows) and not row['ev'] and row.get('printed'):
            gap = rows[i+1].get('printed', 0)-row['printed']
            if 1 < gap <= 128:
                count = gap
        row['num'] = len(output)+1
        output.append(row)
        for _ in range(count-1):
            blank = {k:row[k] for k in ('page','sys','x','step','staff','strings','track','clef')}
            output.append(dict(blank, ev=[], tn=[], sec=[], num=len(output)+1, accidentals=[]))
    return output


def read_rows(data, paths, dialect, meter=4.0):
    by_track = {}
    track_keys = []
    for pi, page in enumerate(data['pages']):
        prior = None
        slot = 0
        for si, system in enumerate(all_systems(page)):
            if system['tab'] and dialect == 'staff':
                if not system['staff']:
                    continue
                # No selectable frets in the document. Keep just the staff,
                # including explicitly numbered multi-measure rests.
                system = dict(system, tab=[], bottom=system['staff'][-1])
            rows = _system_rows(page, paths[pi], system, dialect, pi, si)
            if not rows:
                continue
            current = {'system':system,'rows':rows}
            simultaneous = prior and _joined(page, prior, current)
            if simultaneous:
                slot += 1
            else:
                slot = 0
            n = rows[0]['strings']
            same_layout = simultaneous and prior['rows'][0]['strings']==n
            if not same_layout and n in track_keys and track_keys[slot:slot+1] != [n]:
                slot = track_keys.index(n)
            if slot >= len(track_keys):
                track_keys.append(n)
            if slot >= 16:
                raise ValueError('Too many simultaneous tracks in PDF system.')
            for row in rows:
                row['track'] = slot+1
            by_track.setdefault(slot, []).extend(rows)
            prior = current

    result = []
    for rows in by_track.values():
        result.extend(_numbered_rows(rows))
    times = {r['num']: r['timeSignature'] for r in result if r.get('timeSignature')}
    for row in result:
        if row['num']==1:
            current_meter = meter
        if row['num'] in times:
            current_meter = meter_quarters(times[row['num']])
        row['meter'] = current_meter
        row['sum'] = sum(e['dur'] for e in row['ev'])
    return result


def preset(row, labels=''):
    n = row['strings']
    if not n:
        return 'bass_4_std' if row.get('clef')=='bass' else 'guitar_6_std'
    if n == 4 and re.search('ukulele|尤克里里|尤克里', labels, re.I):
        return 'ukulele_4_std'
    if n == 5 and re.search('banjo|班卓', labels, re.I):
        return 'banjo_5_std'
    bass = n <= 5 or n == 6 and (row.get('clef')=='bass' or re.search('bass|贝斯',labels,re.I))
    return ('bass' if bass else 'guitar') + f'_{n}_std'


def metadata(data, rows, dialect):
    first = rows[0]
    page = data['pages'][first['page']-1]
    step = first['step']
    heading = [text(run) for run in text_runs(c for c in page['chars']
               if c['y'] < first['top']-5*step and c['sz'] >= min(2.55*step, 12)
               and not 0xE000 <= c['cp'] <= 0xF8FF)]
    heading = [s for s in heading if s and not TEMPO.search(s) and not TIME.search(s)]
    title = heading[0] if heading else data.get('meta',{}).get('title') or 'Untitled'
    artist = heading[1] if len(heading)>1 else data.get('meta',{}).get('author') or ''
    tab = heading[2] if len(heading)>2 else ''
    tempos = {str(r['num']):r['tempo'] for r in rows if r.get('tempo')}
    sections = {str(r['num']):r['sec'][0] for r in rows if r['sec']}
    presets = {}
    for row in rows:
        if row['track'] not in presets:
            labels = row['labels']
            if rows[-1]['track']==1:
                labels += ' '+' '.join(heading)
            presets[row['track']] = preset(row, labels)
    p = TUNING_PRESETS[presets[1]]
    return {'title':title,'artist':artist,'tab':tab,'subtitle':'','encoding':'gbk',
            'tempo':tempos.get('1',120), 'tempos':tempos, 'sections':sections,
            'key':first.get('key','CMajor'), 'presets':presets,
            'tuning':list(p['tuning']), 'instrument':p['instrument'],
            'trackName':p['trackName'], 'fretCount':p['fretCount']}
