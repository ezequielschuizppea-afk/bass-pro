"""Attach musical durations, TAB frets, and articulations to horizontal events."""
import re
from .geometry import clusters, text, text_runs, verticals
from .gp7_parser import beams


def _level_count(x, y, scale, beam_lines, flags):
    ys = []
    for left, a, right, b in beam_lines:
        if not min(left, right)-scale*.34 <= x <= max(left, right)+scale*.34:
            continue
        v = a + (b-a)*(x-left)/(right-left)
        if abs(v-y) < 2.8*scale:
            ys.append(abs(v-y))
    levels = clusters(ys, scale*.36)
    # Only count a connected stack at this stem, not nearby independent beams.
    count = 0
    prior = 0
    for dist in levels:
        if dist-prior > .94*scale:
            break
        count += 1
        prior = dist
    for f in flags:
        if abs(f['x']-x) < .8*scale and abs(f['y']-y) < 1.8*scale:
            count = max(count, f['levels'])
    return min(count, 4)


def time_events(page, paths, system, symbols):
    """Resolve both stem directions. Cluster simultaneous heads *before*
    assigning a duration, including offset seconds touching a common stem.
    """
    step = system['step']
    stems = [(x, a, b) for x, a, b, w in verticals(page)
             if 1.35*step <= b-a <= 10*step and w <= .35*step]
    flags = [s for s in symbols if s['k']=='flag']
    beam_lines = list(beams(paths, step))
    events = []
    for s in sorted(symbols, key=lambda s: s['x']):
        if s['k']=='r':
            events.append(dict(s, heads=[]))
        if s['k'] != 'n':
            continue
        x, y = s['x'], s['y']
        candidates = [(abs(abs(cx-x)-.53*step), cx, a, b)
                      for cx, a, b in stems if abs(cx-x) <= .89*step
                      and a-.47*step <= y <= b+.47*step]
        stem = min(candidates)[1:] if candidates else None
        if stem:
            cx, a, b = stem
            far = a if y-a > b-y else b
            count = _level_count(cx, far, step, beam_lines, flags)
            if count:
                s['dur'] = 1/(2**count)
        elif s.get('open'):
            s['dur'] = 4.
        prior = events[-1] if events else None
        if (prior and prior['k']=='n' and (abs(prior['x']-x) <= step*.48 or
                (stem and stem==prior.get('stem') and abs(prior['x']-x) <= step*1.38))):
            prior['heads'].append(s)
            prior['dur'] = min(prior['dur'], s['dur'])
        else:
            events.append(dict(k='n', x=x, y=y, dur=s['dur'], heads=[s], stem=stem))

    for dot in (s for s in symbols if s['k']=='dot'):
        for event in reversed(events):
            if not .25*step < dot['x']-event['x'] <= 1.85*step:
                continue
            heads = event['heads'] or [event]
            if min(abs(h['y']-dot['y']) for h in heads) <= step*.76:
                if not event.get('dot'):
                    event.update(dot=True, dur=event['dur']*1.5)
                break
    return events


def link_tabs(events, tabs, step):
    """Keep legible frets even when the corresponding head is an unknown
    outline or the export contains only TAB. Mark those rhythms as inferred.
    """
    for t in tabs:
        options = [e for e in events if e['k']=='n' and abs(e['x']-t['x']) <= step*1.1
                   and not any(p['string']==t['string'] for p in e.get('tabs', []))]
        if options:
            ev = min(options, key=lambda e: abs(e['x']-t['x']))
        else:
            ev = dict(k='n', x=t['x'], y=None, dur=1., heads=[], uncertain=True)
            events.append(ev)
        ev.setdefault('tabs', []).append(t)
        # Avoid a reference cycle when inspecting or copying parser output.
        t['eventX'] = ev['x']
    events.sort(key=lambda e: e['x'])


def _effect(label):
    name = label.strip().lower().replace(' ', '').rstrip('.')
    if name in ('h','p','h/p','hp','ho','po','hammer','pull'):
        return {'hammer': True}
    if name.startswith(('sl.', 'slide')) or name in ('sl','/', '\\'):
        return {'slide': 'shift'}
    if name in ('pm','p.m','palm-mute','palmmute') or name.startswith(('p.m.-','pm-')):
        return {'palmMute': True}
    if name in ('vib','vibrato','tr') or name.startswith('~'):
        return {'vibrato': True}
    if name in ('harm','harmonic','n.h','nh','<>','<','ah','a.h','ph','p.h'):
        kind = {'ah':'artificial', 'ph':'pinch'}.get(name.replace('.',''), 'natural')
        return {'harmonic': kind}
    if name in ('b','bend','full','1/2','1/4','1½','1+1/2','bend1/2'):
        n = {'1/2':1, '1/4':.5, '1½':3, '1+1/2':3, 'bend1/2':1}.get(name, 2)
        return {'bend': {'type':'bend', 'semitones':n}}
    if name in ('let-ring','letring','l.r'):
        return {'letRing':True}
    return {}


def labels_and_arcs(page, paths, system, events, symbols):
    """Recognize arcs spanning adjacent onsets. Whether an arc is a tie
    depends on the final string and fret, so postpone that decision.
    """
    step = system['step']
    top = system['top']
    bottom = system['bottom']
    notes = [ev for ev in events if ev['k']=='n']
    if not notes:
        return
    rows = [c for c in page['chars'] if top-4.8*step <= c['y'] <= bottom+2*step
            and c['sz'] <= 3*step and c['cp'] < 0xE000]
    for run in text_runs(rows):
        name = text(run)
        x = (run[0]['x'] + run[-1].get('x1', run[-1]['x']))/2
        y = run[0]['y']
        if name == '3' and (top-4*step <= y < top-1.2*step or
                system['staff'] and system['staff'][-1]+.8*step < y < system['staff'][-1]+2.8*step):
            group = sorted(events, key=lambda e: abs(e['x']-x))[:3]
            if (len(group)==3 and min(e['x'] for e in group) < x < max(e['x'] for e in group)
                    and all(e['dur']==group[0]['dur'] for e in group)):
                for e in group:
                    if not e.get('triplet'):
                        e.update(triplet=True, dur=e['dur']*2/3)
            continue
        effect = _effect(name)
        if not effect or (name=='b' and top <= y <= top+4*step):
            continue
        if 'hammer' in effect or 'slide' in effect:
            choices = [e for e in notes if e['x'] <= x+.35*step]
            ev = choices[-1] if choices else notes[0]
        else:
            ev = min(notes, key=lambda e: abs(e['x']-x))
        if abs(ev['x']-x) < 6*step:
            ev.setdefault('effect', {}).update(effect)

    for path in paths:
        items = path['items']
        x0, a, x1, b = path['bbox']
        if not top-5*step <= (a+b)/2 <= bottom+2*step:
            continue
        if len(items) in (1, 2) and all(it[0]=='c' for it in items):
            if not .62*step < x1-x0 < 18*step or b-a > 4*step:
                continue
            left = min(notes, key=lambda e: abs(e['x']-x0))
            right = min(notes, key=lambda e: abs(e['x']-x1))
            if (left['x'] < right['x'] and abs(left['x']-x0)<1.25*step
                    and abs(right['x']-x1)<1.25*step):
                right['arcFrom'] = left['x']
            elif right is notes[0] and x0 < right['x']-step and abs(right['x']-x1)<step:
                right['arcFrom'] = None
        elif len(items)==1 and items[0][0]=='l' and path['w'] and .5*step < b-a < 3*step:
            if not .45*step <= x1-x0 <= 9*step:
                continue
            _, x, y, xx, yy = items[0]
            choices = [e for e in notes if .2*step < x0-e['x'] <= 1.8*step]
            if not choices:
                continue
            ev = choices[-1]
            ys = [h['y'] for h in ev['heads']]
            ys += [system['tab'][t['string']-1] for t in ev.get('tabs', [])]
            if any(abs(v-(a+b)/2) < 1.25*step for v in ys):
                down = (xx-x)*(yy-y) > 0
                kind = 'outDown' if down else 'outUp'
                if any(abs(e['x']-x1) < 1.65*step for e in notes):
                    kind = 'shift'
                ev.setdefault('effect', {}).setdefault('slide', kind)
