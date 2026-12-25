"""GP7/8 outline recognition, adapted from pdf-tab-to-gp5 (reference/LICENSE).

Measurements in that project are for a 4.25 pt staff. Work in staff spaces
here, since different page sizes and systems can use different scales.
"""
import re

from .geometry import text, text_runs, verticals
from ..score_model import TUNING_PRESETS


def symbols(page_paths, system):
    step = system['step']
    top, bottom = system['staff'][0], system['staff'][-1]
    out = []
    for path in page_paths:
        left, a, right, b = path['bbox']
        x, y = (left+right)/2, (a+b)/2
        if not top-4*step < y < bottom+3.5*step:
            continue
        w, h = (right-left)/step, (b-a)/step
        items, fill = path['items'], path['fill'] is not None
        count = len(items)
        curves = sum(item[0]=='c' for item in items)
        if .62 <= h <= 1.24 and .72 <= w <= 1.95 and .75 <= w/h <= 2.1 and (
                curves >= 3 or (count == 4 and fill and w < 1.36)):
            opened = not fill or curves >= 7
            out.append(dict(k='n', x=x, y=y, dur=2. if opened else 1., open=opened))
        elif fill and .16 <= w <= .52 and .16 <= h <= .52 and curves:
            out.append(dict(k='dot', x=x, y=y))
        elif fill and .88 <= w <= 1.14 and 2.55 <= h <= 3 and count >= 45:
            out.append(dict(k='acc', x=x, y=y, alter=1))
        elif fill and .54 <= w <= .95 and 2.08 <= h <= 3.06 and 6 <= count <= 32 and curves:
            out.append(dict(k='acc', x=x, y=y+.46*step, alter=-1))
        elif fill and 2.3 < w < 3.25 and 3.1 < h < 4.2 and curves:
            out.append(dict(k='bass', x=x, y=y))
        elif fill and 1.05 <= w <= 1.58 and 1.34 <= h <= 3.52 and count >= 20:
            # The GP 16th rest has 34 segments. Other fonts are ambiguous;
            # prefer the rhythmic remainder when it has an exact duration.
            out.append(dict(k='r', x=x, y=y, dur=.25 if count == 34 else .5,
                            uncertain=count != 34))
        elif fill and count == 1 and items[0][0]=='re' and 1 <= w <= 1.9 and .38 <= h <= .68:
            out.append(dict(k='r', x=x, y=y, dur=4. if y < top+1.6*step else 2.))
    return out


def beams(paths, step):
    """Return beam endpoints. Slant must be interpolated at the stem x."""
    for path in paths:
        left, y0, right, y1 = path['bbox']
        items = path['items']
        if len(items)==1 and items[0][0]=='l' and .25*step <= (path['w'] or 0) < .85*step:
            _, x0, a, x1, b = items[0]
            if abs(x1-x0) > step and abs(b-a) <= abs(x1-x0)*.48:
                yield x0, a, x1, b
        elif path['fill'] is not None and right-left >= .86*step:
            if len(items)==1 and items[0][0]=='re' and .22 <= (y1-y0)/step <= .78:
                yield left, (y0+y1)/2, right, (y0+y1)/2
            elif 3 <= len(items) <= 4 and all(it[0]=='l' for it in items):
                pts = {(x, y) for _, a, b, c, d in items for x, y in ((a,b),(c,d))}
                if len(pts) != 4:
                    continue
                a, b, c, d = sorted(pts)
                if (abs(a[0]-b[0]) < .2*step and abs(c[0]-d[0]) < .2*step
                        and .22 <= abs(b[1]-a[1])/step <= .8
                        and .22 <= abs(c[1]-d[1])/step <= .8):
                    yield left, (a[1]+b[1])/2, right, (c[1]+d[1])/2


# GP outlines don't have codepoints. These contours are accepted as time
# digits only in vertically aligned pairs straddling the system center.
_TIME_DIGITS = {(22, 18): 1, (31, 31): 2, (32, 21): 4}


def _tab_symbols(paths, system):
    step = system['step']
    bottom = system['bottom']
    center = (system['top']+bottom)/2
    digits = []
    for path in paths:
        left, a, right, b = path['bbox']
        x, y = (left+right)/2, (a+b)/2
        if path['fill'] is None or not system['top'] < y < bottom+6*step:
            continue
        w, h = (right-left)/step, (b-a)/step
        items = path['items']
        count = len(items)
        curves = sum(item[0]=='c' for item in items)
        if 1 < w < 2 and 1.82 < h < 2.2 and (count, curves) in _TIME_DIGITS:
            digits.append((x, y, _TIME_DIGITS[count, curves]))
        elif y < bottom and .95 <= w <= 1.5 and .4 < h < .72 and (
                (count == 8 and curves == 4) or (count == 1 and items[0][0]=='re')):
            yield dict(k='r', x=x, y=y, dur=4. if y < center else 2., heads=[])
        elif y < bottom and .9 < w < 1.3 and 2.7 < h < 3.2 and curves == 34:
            yield dict(k='r', x=x, y=y, dur=1., heads=[])
        elif y > bottom and 1 < w < 1.55 and 2.7 < h < 3.8 and curves == 9:
            yield dict(k='flag', x=left, y=b, levels=1)
        elif y > bottom and .18 < w < .56 and .18 < h < .56 and curves == 4:
            yield dict(k='dot', x=x, y=y)
    for x, y, num in digits:
        if abs(y-center+step) > .38*step:
            continue
        for u, v, den in digits:
            if abs(u-x) < .5*step and abs(v-center-step) < .38*step:
                yield dict(k='meter', x=x, y=y, value=(num, den))


def tab_events(page, paths, system):
    """In bare TAB, stems end below the bottom string at a common baseline.

    Seed events at those x coordinates before grouping digits into frets.
    A short, detached stem denotes a half note; a flag or beam stack
    subdivides a quarter. Unmarked frets keep the shared spacing fallback.
    """
    from .events import _level_count
    step, bottom = system['step'], system['bottom']
    syms = list(_tab_symbols(paths, system))
    flags = [s for s in syms if s['k']=='flag']
    dots = [s for s in syms if s['k']=='dot']
    beam_lines = list(beams(paths, step))
    events = [s for s in syms if s['k']=='r']
    for x, a, b, width in verticals(page):
        if not (width <= .35*step and 2.3*step <= b-bottom <= 6*step
                and b-a >= 1.25*step and a >= system['top']-.2*step):
            continue
        levels = _level_count(x, b, step, beam_lines, flags)
        dur = 1./2**levels if levels else (2. if b-a < 2*step else 1.)
        dotted = any(.23*step < dot['x']-x < 1.1*step and
                     -.2*step < b-dot['y'] < 1.6*step for dot in dots)
        events.append(dict(k='n', x=x, y=b, heads=[], dot=dotted,
                           dur=dur*1.5 if dotted else dur))
    return syms, events


def tab_articulations(rows, paths, system):
    """Resolve arcs joining slides and ties to an unprinted fret."""
    step = system['step']
    notes = [e for r in rows for e in r['ev'] if e['k']=='n']
    for path in paths:
        x, a, u, b = path['bbox']
        if not (len(path['items']) == 2 and all(t[0]=='c' for t in path['items'])
                and system['top']-step < a < system['bottom']+step and b-a < 3*step):
            continue
        group = [e for e in notes if x-1.6*step < e['x'] < u+1.6*step]
        if len(group) < 2 or abs(group[0]['x']-x)>1.6*step or abs(group[-1]['x']-u)>1.6*step:
            continue
        left, right = group[0], group[-1]
        if len(group) == 2 and left.get('tabs') and not right.get('tabs'):
            right.update(arcFrom=left['x'], tabs=[dict(t) for t in left['tabs']])
        for event in group[:-1]:
            if event.get('effect', {}).get('slide') == 'shift':
                event['effect']['slide'] = 'legato'


def _marked_pages(data, paths):
    """Include empty systems identified by the outlined T/A/B clef."""
    pages = []
    for page, drawings in zip(data['pages'], paths):
        marks = []
        for path in drawings:
            items = path['items']
            if len(items) == 36 and sum(t[0]=='c' for t in items) == 8:
                x, y, a, b = path['bbox']
                if 3.2*(a-x) < b-y < 4.2*(a-x):
                    marks.append(((x+a)/2, (y+b)/2))
        pages.append(dict(page, tabClefs=marks))
    return dict(data, pages=pages)


def parse_bars(data, paths, meter=4.0):
    from .vector import read_rows
    return read_rows(_marked_pages(data, paths), paths, 'gp7', meter)


def _drop_d(label, strings):
    circled = chr(0x245f + strings)
    prefix = rf'(?:{circled}|\({strings}\)|(?<![/\w]){strings})\s*=\s*'
    return bool(re.search(rf'(?:\bdrop(?:ped)?[\s-]*|{prefix})d\b(?![#♯♭])', label, re.I))


def _has_drop_d(page, paths, first):
    for run in text_runs(c for c in page['chars'] if c['y'] < first['top']):
        label = text(run)
        if _drop_d(label, first['strings']):
            return True
        # GP may draw ④ as a path and leave only "= D" selectable.
        if first['strings'] != 4 or not re.fullmatch(r'=\s*D', label, re.I):
            continue
        start = run[0]
        size = start['sz']
        for path in paths:
            x, y, a, b = path['bbox']
            if (abs(a-start['x']) < .5*size and abs(b-start['y']) < .35*size
                    and .85*size < a-x < 1.15*size and .85*size < b-y < 1.15*size
                    and len(path['items']) == 30 and sum(t[0]=='c' for t in path['items']) == 16):
                return True
    return False


def guess(data, rows, paths=None):
    from .vector import metadata
    cfg = metadata(data, rows, 'gp7')
    preset = cfg['presets'][1]
    if preset in ('bass_4_std', 'guitar_6_std') and len(cfg['presets']) == 1:
        first = rows[0]
        idx = first['page']-1
        if _has_drop_d(data['pages'][idx], paths[idx] if paths else (), first):
            key = preset.replace('_std', '_dropd')
            cfg['presets'][1] = key
            p = TUNING_PRESETS[key]
            cfg.update(tuning=list(p['tuning']), instrument=p['instrument'],
                       trackName=p['trackName'], fretCount=p['fretCount'])
    return cfg
