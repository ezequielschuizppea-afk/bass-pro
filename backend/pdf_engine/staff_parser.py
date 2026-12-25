"""Five-line staff, LilyPond glyphs and concert-pitch TAB assignment."""
import re

from .events import _level_count
from .gp7_parser import beams
from .geometry import boundaries, text, text_runs, verticals
from ..score_model import FIFTHS_TO_KEY, KEY_SIGNATURES, auto_fingering_sequence

_PCS = (0, 2, 4, 5, 7, 9, 11)
_SHARPS = (3, 0, 4, 1, 5, 2, 6)
_FLATS = (6, 2, 5, 1, 4, 0, 3)


_BOTTOM = {'treble': 30, 'treble_8vb': 23, 'bass': 18, 'alto': 24, 'tenor': 22}
_DIGITS = 'zero one two three four five six seven eight nine'.split()
_ALTER = {'sharp': 1, 'flat': -1, 'natural': 0, 'doublesharp': 2, 'flatflat': -2}


def _pitch(y, lines, clef, fifths, accidental=None):
    # Diatonic steps above C0. C clefs anchor middle C on line 3 or 4.
    if isinstance(clef, bool):
        clef = 'bass' if clef else 'treble'
    index = _BOTTOM[clef] + round((lines[-1]-y)*8/(lines[-1]-lines[0]))
    octave, letter = divmod(index, 7)
    if accidental is None:
        accidental = (1 if letter in _SHARPS[:max(0, fifths)] else
                      -1 if letter in _FLATS[:max(0, -fifths)] else 0)
    return max(0, min(127, (octave+1)*12+_PCS[letter]+accidental))


def assign(rows, headers, track):
    """Carry local accidentals through a single measure at the same octave."""
    pitches = []
    events = []
    clef = 'treble'
    for row in rows:
        lines = row['staff']
        step = row['step']
        if row['clef']:
            clef = row['clef']
        fifths = KEY_SIGNATURES[headers[row['num']-1]['keySignature']]['fifths']
        alters = {}
        for ev in expanded_events(row):
            if ev['k'] != 'n':
                continue
            chord = []
            for head in ev['heads']:
                y = head['y']
                pos = round((lines[-1]-y)*2/step)
                candidates = [acc for acc in row['accidentals']
                              if 0 <= head['x']-acc['x'] <= 2.6*step and abs(acc['y']-y) <= .4*step]
                if candidates:
                    alters[pos] = max(candidates, key=lambda a: a['x'])['alter']
                chord.append(_pitch(y, lines, clef, fifths, alters.get(pos)))
                if row.get('lilypond'):
                    # Retain enharmonic spelling in the editor (C# vs Db).
                    head['staffStep'] = 7 + _BOTTOM[clef] + pos
            pitches.append(chord)
            events.append(ev)
    fingerings = auto_fingering_sequence(pitches, track['tuning'], track['fretCount'])
    for ev, chord, fingering in zip(events, pitches, fingerings):
        ev['tabs'] = []
        for pitch, head, (string, fret) in zip(chord, ev['heads'], fingering):
            note = dict(midi=pitch, string=string, fret=fret, dead=head.get('dead',False))
            if 'staffStep' in head:
                note['staffStep'] = head['staffStep']
            if head.get('harmonic'):
                note['effect'] = {'harmonic':'natural'}
            ev['tabs'].append(note)


def expanded_events(row):
    for event in row['ev']:
        yield from event.get('graces', ())
        yield event


def symbols(page, system):
    """Normalize origins and advance widths, never the font-wide ascent box."""
    step = system['step']
    top, bottom = system['staff'][0], system['staff'][-1]
    for g in system['glyphs']:
        x, y, name = g['x'], g['y'], g['name']
        center = x + g['width']/2
        family, _, suffix = name.partition('.')
        if family == 'noteheads' and suffix in ('s0','s1','s2'):
            yield dict(k='n', x=center, y=y, dur=4./2**int(suffix[1]),
                       grace=g['size'] < 3.3*step)
        elif family == 'rests' and re.fullmatch(r'[0-7](?:o)?', suffix):
            yield dict(k='r', x=center, y=y, dur=4./2**int(suffix[0]))
        elif family == 'accidentals' and suffix in _ALTER:
            yield dict(k='acc', x=center, y=y, alter=_ALTER[suffix], small=g['size']<3.3*step)
        elif name == 'dots.dot':
            yield dict(k='dot', x=center, y=y)
        elif family == 'clefs':
            clef = suffix.split('_')[0]
            if clef == 'G':
                octave = any(c['cp']==56 and abs(c['x']-center)<step
                             and 1.5*step < c['y']-bottom < 3.5*step for c in page['chars'])
                kind = 'treble_8vb' if octave else 'treble'
            elif clef == 'F':
                kind = 'bass'
            elif clef == 'C':
                kind = 'tenor' if y < top+1.5*step else 'alto'
            else:
                continue
            yield dict(k='clef', x=x, y=y, value=kind)
        elif name in _DIGITS:
            yield dict(k='digit', x=center, y=y, value=_DIGITS.index(name))
        elif name in ('timesig.C44','timesig.C22'):
            yield dict(k='meter', x=center, y=y, value=(4,4) if suffix=='C44' else (2,2))


def _timed_symbols(page, paths, system, syms):
    """Measure each stem independently before merging polyrhythmic chords."""
    step = system['step']
    stems = [(x,a,b) for x,a,b,w in verticals(page)
             if 1.35*step <= b-a <= 11*step and w <= .14*step]
    # A long stem can cross the midpoint between staves, so match flags by
    # their actual position at the tip even if the glyph fell outside this staff.
    flags = [dict(x=g['x'],y=g['y'],levels=int(g['name'][-1])-2)
             for g in page['music'] if re.fullmatch(r'flags\.[ud][3-7]',g['name'])]
    beam_lines = list(beams(paths, step))
    timed = sorted((s for s in syms if s['k'] in ('n','r')), key=lambda s:s['x'])
    for s in timed:
        if s['k'] != 'n' or s['dur'] == 4:
            continue
        x, y = s['x'], s['y']
        choices = [(abs(abs(cx-x)-.59*step), cx,a,b) for cx,a,b in stems
                   if abs(cx-x)<.84*step and a-.46*step <= y <= b+.46*step]
        if choices:
            cx,a,b = s['stem'] = min(choices)[1:]
            if s['dur'] == 1:
                tip = a if y-a > b-y else b
                s['dur'] = 2.**-_level_count(cx,tip,step,beam_lines,flags)
    for dot in (s for s in syms if s['k']=='dot'):
        nearby = [s for s in timed if .4*step < dot['x']-s['x'] < 3.05*step
                  and abs(dot['y']-s['y']) <= .65*step]
        if nearby:
            note = min(nearby, key=lambda s: abs(dot['y']-s['y'])+.1*(dot['x']-s['x']))
            if not note.get('dot'):
                note.update(dot=True, dur=1.5*note['dur'])
    return timed


def _same_onset(previous, symbol, step):
    # LilyPond offsets simultaneous voices by half a head, and seconds
    # or unisons by a full head. Compare all members of a chord.
    x = symbol['x']
    if x-previous['x'] < .8*step:
        return True
    stem = symbol.get('stem')
    for head in previous['heads']:
        dx = (x-head['x'])/step
        other = head.get('stem')
        if dx < .8 or (dx < 1.42 and stem and stem == other):
            return True
        if abs(dx-1.31) < .1:
            if abs(symbol['y']-head['y']) < .1*step:
                return True
            if stem and other and (stem[0]-x)*(other[0]-head['x']) < 0:
                return True
    return False


def _onsets(timed, step):
    events, graces = [], []
    for s in timed:
        x, y = s['x'], s['y']
        heads = [s] if s['k']=='n' else []
        if s.get('grace'):
            graces.append(dict(k='n', heads=heads, x=x, y=y, dur=.25, grace=True))
            continue
        prev = events[-1] if events else None
        if prev and not graces and _same_onset(prev, s, step):
            prev['lengths'].add(s['dur'])
            if s['dur'] != prev['dur'] or s['k'] != prev['k']:
                prev['polyphonic'] = True
            if s['dur'] < prev['dur']:
                prev.update(dur=s['dur'], dot=s.get('dot',False))
            if heads:
                prev['k'] = 'n'
                prev['heads'].extend(heads)
        else:
            events.append(dict(k=s['k'], heads=heads, x=x, y=y, dur=s['dur'], lengths={s['dur']},
                               dot=s.get('dot',False), graces=graces))
            graces = []
    # Do not silently discard an ornament at an incomplete system edge.
    for grace in graces:
        grace.pop('grace')
        grace['uncertain'] = True
    return events + graces


def align_voices(row):
    """Find common onsets without quantizing the engraved horizontal spacing.

    A dotted melody can continue across the next bass attack. Advance to
    the earliest end of either voice only if that grid accounts for the
    whole bar. Longer notes are still truncated in our single-voice model.
    """
    events = row['ev']
    total = sum(e['dur'] for e in events)
    if (abs(total-row['meter']) < .001 or not any(e.get('polyphonic') for e in events)
            or any(e.get('triplet') for e in events)):
        return
    held, intervals = set(), []
    for e in events:
        lengths = e.get('lengths', {e['dur']})
        if total < row['meter']:
            # A voice can end before the next attack. Prefer the common
            # duration of multiple agreeing heads in a chord.
            votes = [h['dur'] for h in e['heads']]
            intervals.append(max(sorted(lengths), key=votes.count))
        else:
            held.update(lengths)
            delta = min(held)
            intervals.append(delta)
            held = {d-delta for d in held if d > delta}
    if abs(sum(intervals)-row['meter']) < .001:
        for e, q in zip(events,intervals):
            if e['dur'] != q:
                e.update(dur=q, uncertain=True)


def _repeat_dots(syms, system):
    top, step = system['top'], system['step']
    dots = [s for s in syms if s['k']=='dot']
    return [s['x'] for s in dots if abs(s['y']-top-1.5*step)<.1*step
            and any(abs(t['x']-s['x'])<.1*step and abs(t['y']-s['y']-step)<.1*step
                    for t in dots)]


def _tie_candidates(paths, events, step):
    """A flat-ended arc between consecutive equal single heads can be a tie.
    Exclude longer bowing slurs and defer the sounding pitch check to TAB.
    """
    for path in paths:
        items = path['items']
        if path['fill'] is None or len(items)!=2 or not all(it[0]=='c' for it in items):
            continue
        (x,y), _, _, (u,v) = items[0][1]
        if abs(y-v) > .12*step or u <= x:
            continue
        for left,right in zip(events,events[1:]):
            if len(left['heads']) != 1 or len(right['heads']) != 1 or right.get('graces'):
                continue
            if (abs(left['x']-x) < .75*step and abs(right['x']-u) < .75*step
                    and abs(left['y']-right['y']) < .1*step and abs(y-left['y']) < 1.1*step):
                right['tieCandidate'] = True
                break


def lilypond_rows(page, paths, system, pi, si):
    from .vector import _signature, TEMPO
    step, top = system['step'], system['top']
    syms = list(symbols(page,system))
    clef = next((s['value'] for s in syms if s['k']=='clef'), None)
    repeats = _repeat_dots(syms, system)
    timed = _timed_symbols(page, paths, system, syms)
    # LilyPond uses stroked rules for barlines and filled rectangles for
    # stems. The latter often happen to span exactly four staff spaces.
    xs = boundaries({'lines':page['lines']}, system)
    start_repeat = len(xs)>2 and not any(t['x']<xs[1] for t in timed) and xs[1]-xs[0]<12*step
    repeat_x = xs.pop(1) if start_repeat else xs[0]
    runs = list(text_runs(c for c in page['chars'] if top-6*step < c['y'] < top))
    rows = []
    for a,b in zip(xs,xs[1:]):
        subset = [s for s in syms if a <= s['x'] < b]
        events = _onsets([s for s in timed if a <= s['x'] < b], step)
        # A repeat sign after the clef or a cautionary key after a final
        # double rule does not enclose a measure.
        if not events and (a==xs[0] or b==xs[-1]) and b-a < 12*step:
            continue
        first = events[0]['x'] if events else b
        row = dict(page=pi+1, sys=si, x=[a,b], ev=events, tn=[], sec=[], top=top, lilypond=True,
                   step=step, staff=system['staff'], strings=0, labels='', clef=clef)
        left = repeat_x if not rows else a
        if any(0 < x-left < 2.5*step for x in repeats):
            row['repeatOpen'] = True
        if any(0 < b-x < 2.5*step for x in repeats):
            row['repeatClose'] = 2
        signature = _signature(subset, [], system, a, first)
        if signature:
            row['timeSignature'] = dict(num=signature[0], den=signature[1])
        acc = [s for s in subset if s['k']=='acc']
        key = [s for s in acc if not s['small'] and s['x'] < first-2*step and
               (not rows or s['x'] < a+8*step) and top-step <= s['y'] <= top+5*step]
        fifths = sum(s['alter'] for s in key)
        if (key or not rows and clef) and fifths in FIFTHS_TO_KEY:
            row['key'] = FIFTHS_TO_KEY[fifths]
        row['accidentals'] = [s for s in acc if s not in key]
        for run in runs:
            x, label = run[0]['x'], text(run)
            if (signature and not rows and x < a and label[:1].isalpha()
                    and run[0]['sz'] > 1.7*step):
                row['sec'].append(label)
            if not a <= x < b:
                continue
            tempo = TEMPO.search(label)
            if tempo and 20 <= int(tempo[1]) <= 400:
                row['tempo'] = int(tempo[1])
            if label == '3' and x > a+step:
                trio = sorted(events,key=lambda e:abs(e['x']-x))[:3]
                if len(trio)==3 and all(e['dur']==trio[0]['dur'] for e in trio):
                    for e in trio:
                        e.update(triplet=True, dur=e['dur']*2/3)
        rows.append(row)
    _tie_candidates(paths, [e for row in rows for e in row['ev']], step)
    return rows


def part_defaults(data, rows, cfg):
    """Keep source clefs and patches separate from playable TAB tunings."""
    meta = data['meta']
    cfg.update(title=meta.get('title') or cfg['title'],
               artist=meta.get('author') or cfg['artist'], encoding='utf-8')
    first = rows[0]
    # In a suite the first backward repeat of a movement can omit its
    # opening sign. Never jump across an intervening movement heading.
    start = None
    for row in rows:
        if row['track'] != 1:
            continue
        if row.get('sec'):
            start = row
        if row.get('repeatOpen'):
            start = None
        if row.get('repeatClose') and start:
            start['repeatOpen'] = True
            start = None
    if len(cfg['presets']) == 1 and first['clef']=='bass' and re.search(
            r'\b(?:violon)?cello\b|大提琴', cfg['title'], re.I):
        # Cello chords may be rolled. The fretted single-voice approximation
        # needs distinct strings for low simultaneous notes (e.g. D2 and F2).
        first['part'] = dict(name='大提琴 · 四弦贝斯指法', instrument=42)
        cfg.update(trackName=first['part']['name'], instrument=42)
    elif len(cfg['presets']) > 1:
        page = data['pages'][first['page']-1]
        braces = [g['y'] for g in page['music'] if g['name'].startswith('brace')]
        parts = [r for r in rows if r['num']==1]
        for r in parts:
            r['part'] = dict(name=f"声部 {r['track']}")
        for upper,lower in zip(parts,parts[1:]):
            if any(upper['staff'][-1] < y < lower['top'] for y in braces):
                upper['part'] = dict(name='钢琴 · 上谱表', instrument=0)
                lower['part'] = dict(name='钢琴 · 下谱表', instrument=0)
        cfg['trackName'] = first['part']['name']


def parse(data, paths, overrides=None):
    from .converter import convert_vector
    return convert_vector(data, paths, 'staff', overrides or {})
