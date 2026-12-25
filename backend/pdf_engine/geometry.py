"""Find staff/TAB systems in page coordinates. All matching tolerances are
fractions of the *local* staff or string spacing, in PDF points.
"""
import re
from statistics import median


def clusters(values, tolerance):
    groups = []
    for x in sorted(values):
        if groups and x - groups[-1][0] <= tolerance:
            groups[-1].append(x)
        else:
            groups.append([x])
    return [median(g) for g in groups]


def text_runs(chars):
    """Yield spatially separate text labels even if PDF objects are shuffled."""
    rows = []
    for c in sorted(chars, key=lambda c: (c['y'], c['x'])):
        if rows and abs(rows[-1][0]['y'] - c['y']) < max(.5, .22*c['sz']):
            rows[-1].append(c)
        else:
            rows.append([c])
    for row in rows:
        run = []
        for c in sorted(row, key=lambda c: c['x']):
            if run and c['x'] - run[-1].get('x1', run[-1]['x'] + .6*c['sz']) > .58*c['sz']:
                yield run
                run = []
            run.append(c)
        if run:
            yield run


def text(run):
    return ''.join(chr(c['cp']) for c in run).strip()


def _line_groups(page):
    rules = [(min(x, a), max(x, a), (y+b)/2)
             for x, y, a, b, w in page.get('lines', [])
             if abs(y-b) < .4 and abs(x-a) >= 14 and w is not None and w < 1.8]
    # Dense GP TAB runs leave only short strokes between the fret numbers.
    # Keep fragments sharing an actual rule's height; avoid ledger lines.
    ruled = {v for _, _, v in rules}
    rules.extend((min(x, a), max(x, a), y) for x, y, a, b, w in page.get('lines', [])
                 if y == b and y in ruled and 0 < abs(x-a) < 14 and w is not None and w < .5)
    rules.extend((x, a, (y+b)/2) for x, y, a, b, _ in page.get('rects', [])
                 if b-y < 1.2 and a-x > 20)
    ys = clusters((y for x, a, y in rules), .34)
    ys = [y for y in ys if sum(a-x for x, a, v in rules if abs(v-y)<.35) >= 30]
    # Ignore ledger lines and individual beams between two staffs. Search for
    # an arithmetic progression rather than requiring consecutive y values.
    out = []
    while len(ys) >= 4:
        head = ys.pop(0)
        candidates = []
        for nxt in ys:
            step = nxt-head
            if step > 19:
                break
            if step < 1.8:
                continue
            group = [head, nxt]
            for y in ys:
                if abs(y - (head+len(group)*step)) < .15*step:
                    group.append(y)
                    if len(group) == 8:
                        break
            if len(group) >= 4:
                candidates.append(group)
        if not candidates:
            continue
        group = max(candidates, key=len)
        # A long beam at the next grid position must not become a string.
        lengths = [sum(a-x for x, a, v in rules if abs(v-y)<.35) for y in group]
        group = [y for y, length in zip(group, lengths) if length >= .08*max(lengths)]
        if len(group) < 4 or group[0] != head:
            continue
        ys = [v for v in ys if v > group[-1]]
        segments = sorted({(a, b) for a, b, y in rules if abs(y-group[2]) < .35})
        out.append((group, segments))
    return out


def _spacing(lines):
    return median(b-a for a, b in zip(lines, lines[1:]))


def _has_tabs(page, lines):
    gap = _spacing(lines)
    return any(c['cp'] in (*range(48, 58), 88, 120) and .55*gap <= c['sz'] <= 1.9*gap
               and any(-.05*gap <= c['y']-y <= .8*gap for y in lines)
               for c in page['chars'])


def _five_string_tab(page, lines, segs):
    # A time signature can resemble two frets on a bare five-line staff.
    # Accept an explicit TAB label or well-separated frets on the rules.
    step = _spacing(lines)
    if any(g['name'].startswith('clefs.') and lines[0] <= g['y'] <= lines[-1]
           for g in page.get('music', ())):
        return False
    inside = [c for c in page['chars'] if lines[0]-step <= c['y'] <= lines[-1]+step]
    if any(c['cp'] in (0xE06D,0xE06E) for c in inside):
        return True
    if any(re.fullmatch('TAB', text(run), re.I) for run in text_runs(inside)):
        return True
    xs = [c['x'] for c in inside if chr(c['cp']) in '0123456789xX'
          and .55*step <= c['sz'] < 1.7*step
          and any(-.05*step <= c['y']-y < .72*step for y in lines)]
    return xs and max(xs)-min(xs) > max(4*step, .08*(segs[-1][1]-segs[0][0]))


def all_systems(page):
    """Find paired staff + TAB, unpaired TAB, and unpaired staves."""
    if page.get('music'):
        # LilyPond strokes continuous rules, but also outlines filled beams.
        # Short horizontal beam edges can complete a spurious six-line grid.
        long_rules = [l for l in page['lines'] if abs(l[0]-l[2]) >= .25*page['width']]
        groups = _line_groups({'lines':long_rules})
    else:
        groups = _line_groups(page)
    out = []
    i = 0
    while i < len(groups):
        lines, segs = groups[i]
        step = _spacing(lines)
        staff = lines if len(lines) == 5 else []
        tab = [] if staff else lines
        # A printed TAB clef also identifies systems containing only rests.
        tab_clef = any(abs(y-(lines[0]+lines[-1])/2) < .5*step
                       and abs(x-segs[0][0]) < 3*step for x, y in page.get('tabClefs', ()))
        if staff and (tab_clef or _five_string_tab(page, lines, segs)):
            tab, staff = staff, []
        if staff and i+1 < len(groups):
            lower, _ = groups[i+1]
            dy = (lower[0] - lines[0])/step
            ratio = _spacing(lower)/step
            if 5.6 <= dy <= 16 and .82 <= ratio <= 2.7 and (
                    len(lower) != 5 or _five_string_tab(page, lower, groups[i+1][1])
                    or ratio > 1.2 and not page.get('music') and _has_tabs(page, lower)):
                tab = lower
                i += 1
        if not staff:
            if not tab_clef and not _has_tabs(page, tab):
                i += 1
                continue
            # The middle string can end at a fret well before the final
            # barline. Use the combined extent of all the strings.
            spans = [(min(x, a), max(x, a)) for x, y, a, b, w in page.get('lines', [])
                     if abs(y-b)<.4 and w is not None and w<1.8 and abs(x-a)>=14
                     and any(abs(y-v)<.35 for v in tab)]
            if spans:
                segs = [(min(a for a, b in spans), max(b for a, b in spans))]
        out.append({'staff': staff, 'tab': tab, 'segs': segs,
                    'step': step if staff else step/1.5,
                    'top': lines[0], 'bottom': (tab or lines)[-1]})
        i += 1
    if page.get('music'):
        staves = [s for s in out if s['staff']]
        for s in staves:
            s['glyphs'] = []
        # Ledger notes belong on a line or space. In grand staves that grid
        # can disambiguate a note slightly closer to the other staff.
        for g in page['music']:
            if staves:
                def distance(s):
                    dy = abs(g['y']-s['staff'][2])/s['step']
                    if g['name'].startswith(('noteheads.', 'accidentals.', 'dots.')):
                        dy += 6*abs(2*dy-round(2*dy))
                    return dy
                owner = min(staves, key=distance)
                owner['glyphs'].append(g)
    return out


def systems(page):
    return [s for s in all_systems(page) if s['tab']]


def verticals(page):
    for x, y, a, b, width in page.get('lines', []):
        if abs(x-a) < .45 and width is not None:
            yield (x+a)/2, min(y, b), max(y, b), width
    for x, y, a, b, filled in page.get('rects', []):
        if filled and 0 < a-x < .35*(b-y):
            yield (x+a)/2, y, b, a-x


def boundaries(page, system, stems=()):
    """Support both segmented rules and continuous rules with barlines."""
    scale = system['step']
    segs = system['segs']
    start = min(a for a, b in segs)
    end = max(b for a, b in segs)
    bounds = [start, end]
    if system['staff']:
        bounds += [b for a, b in segs if b-a > scale*4]
    for x, y0, y1, width in verticals(page):
        # Exclude just the stem stroke, preserving independent evidence
        # at the same x from segmented rules or a matching TAB barline.
        if not start < x < end or (x, y0, y1) in stems:
            continue
        if any(lines and abs(y0-lines[0]) < scale*.32 and abs(y1-lines[-1]) < scale*.32
               for lines in (system['staff'], system['tab'], [system['top'], system['bottom']])):
            bounds.append(x)
    xs = clusters(bounds, 1.2*scale)
    xs[0], xs[-1] = start, end
    return xs


def tab_notes(page, system, left, right, onsets=()):
    """Group adjacent digits per string, preserving chords and ghost notes."""
    lines = system['tab']
    gap = _spacing(lines)
    by_string = [[] for _ in lines]
    for c in page['chars']:
        if not left <= c['x'] < right or chr(c['cp']) not in '0123456789()xX':
            continue
        if not .54*gap <= c['sz'] <= 1.85*gap:
            continue
        baseline = c['y'] - min(.43*gap, .34*c['sz'])
        i = min(range(len(lines)), key=lambda j: abs(lines[j]-baseline))
        if abs(lines[i]-baseline) > gap*.45:
            continue
        by_string[i].append(c)

    notes = []
    for string, chars in enumerate(by_string, 1):
        chars.sort(key=lambda c: c['x'])
        i = 0
        while i < len(chars):
            first = i
            c = chars[i]
            i += 1
            token = chr(c['cp'])
            if token in '()':
                continue
            dead = token in 'xX'
            end = c.get('x1', c['x'] + .5*c['sz'])
            if (not dead and i < len(chars) and chr(chars[i]['cp']) in '0123456789'
                    and -.2*gap <= chars[i]['x']-end < .18*gap
                    # If the first digit already sits on its own stem, the
                    # following one belongs to the next attack.
                    and not any(abs(x-(c['x']+end)/2) < .15*gap for x in onsets)
                    and int(token+chr(chars[i]['cp'])) <= 36):
                token += chr(chars[i]['cp'])
                end = chars[i].get('x1', chars[i]['x'] + .5*c['sz'])
                i += 1
            ghost = (first > 0 and chars[first-1]['cp'] == 40 and i < len(chars)
                     and chars[i]['cp'] == 41 and chars[i]['x']-end < gap*.5)
            notes.append({'x': (c['x']+end)/2, 'string': string, 'dead': dead,
                          'ghost': ghost, 'fret': 0 if dead else int(token)})
    return sorted(notes, key=lambda n: (n['x'], n['string']))
