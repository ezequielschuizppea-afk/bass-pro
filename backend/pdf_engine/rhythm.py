# -*- coding: utf-8 -*-
"""Enhanced rhythm solver & auto-repair for any meter + tuplets + chords.

Guitar Pro spaces horizontal slots as ``w(d) = k * (OFFSET + d)`` where d is
in quarter notes. We fit k per document (and fall back to per-system medians
when page justification varies significantly), then use dynamic programming to
repair any bar whose parsed durations don't sum to the meter.
"""
from statistics import median

OFFSET = 0.353
STANDARD_GRID = (4.0, 3.0, 2.0, 1.5, 1.0, 0.75, 0.5, 0.375, 0.25, 0.1875, 0.125, 0.0625)
TRIPLET_GRID = (4.0/3.0, 2.0/3.0, 1.0/3.0, 1.0/6.0, 1.0/12.0)
TOL = 1e-3

# LCM(64, 3) = 192 allows exact integer representation of 1/64 AND triplets!
SCALE = 192
STD_UNITS = tuple(int(round(g * SCALE)) for g in STANDARD_GRID)
ALL_UNITS = tuple(sorted(set(STD_UNITS) | {int(round(g * SCALE)) for g in TRIPLET_GRID}, reverse=True))
STD_SET = frozenset(STD_UNITS)
ALL_SET = frozenset(ALL_UNITS)


def _events(row):
    return sorted([e for e in row['ev'] if e['k'] in ('n', 'r')], key=lambda e: e['x'])


def fit_scale(rows, meter=4.0):
    """Estimate global k (points per quarter note) from exact-sum bars."""
    ratios = []
    for row in rows:
        bar_meter = row.get('meter', meter)
        ev = _events(row)
        if len(ev) < 2 or abs(sum(e['dur'] for e in ev) - bar_meter) > TOL:
            continue
        for a, b in zip(ev, ev[1:]):
            dx = b['x'] - a['x']
            if dx > 1.0:
                ratios.append(dx / (OFFSET + a['dur']))
    return median(ratios) if ratios else None


def fit_system_scales(rows, meter=4.0):
    """Estimate per-(page, sys) scale factor for better justified-line accuracy."""
    by_sys = {}
    for row in rows:
        key = (row.get('track', 1), row.get('page', 1), row.get('sys', 0))
        bar_meter = row.get('meter', meter)
        ev = _events(row)
        if len(ev) < 2 or abs(sum(e['dur'] for e in ev) - bar_meter) > TOL:
            continue
        for a, b in zip(ev, ev[1:]):
            dx = b['x'] - a['x']
            if dx > 1.0:
                by_sys.setdefault(key, []).append(dx / (OFFSET + a['dur']))
    return {k: median(v) for k, v in by_sys.items() if len(v) >= 2}


def estimate(row, meter=4.0, k=None, allow_triplets=True):
    """Re-estimate durations for a single bar via DP shortest-path."""
    ev = _events(row)
    if not ev or len(ev) > 192:
        return None
    if row.get('repeatClose') and row.get('lilypond') and sum(e['dur'] for e in ev)<meter:
        # A shortened repeat ending can complement the opening pickup.
        return None
    if len(ev) == 1:
        # An explicit isolated note could be an anacrusis. Do not stretch it
        # to the full bar without supporting evidence.
        if ev[0]['k']=='n' and not ev[0].get('uncertain'):
            return None
        target_u = int(round(meter * SCALE))
        if target_u in STD_SET:
            return [meter]
        return None
    if all(e.get('uncertain') for e in ev) and int(round(meter*SCALE/len(ev))) in STD_SET:
        equal = meter/len(ev)
        if equal in STANDARD_GRID:
            return [equal]*len(ev)
    if not k:
        # Fallback: compute local k from spacing assuming evenly proportioned bar
        total_dx = ev[-1]['x'] - ev[0]['x']
        if total_dx <= 1.0:
            return None
        k = total_dx / ((len(ev)-1)*(meter/len(ev) + OFFSET))

    def _solve(units, unit_set):
        target = int(round(meter * SCALE))
        gaps = [max(0.05, (b['x'] - a['x']) / k - OFFSET) for a, b in zip(ev, ev[1:])]
        # Rescale gaps softly if sum deviates wildly (handles wide/narrow bars)
        grid = [u / SCALE for u in units]
        tail_guess = meter - sum(min(grid, key=lambda g: abs(g - gap)) for gap in gaps)

        paths = {0: (0.0, ())}
        for i, gap in enumerate(gaps):
            nxt = {}
            event = ev[i]
            if event.get('triplet') or event.get('dot'):
                allowed = (round(event['dur']*SCALE),)
            else:
                allowed = units
            for total, (cost, path) in paths.items():
                for u in allowed:
                    t = total + u
                    if t > target-(len(ev)-i-1)*min(units):
                        continue
                    if u not in unit_set:
                        continue
                    c = cost + min(1, abs(u / SCALE - gap))
                    if not event.get('uncertain'):
                        c += 1.25 * abs(u / SCALE - event['dur'])
                    if t not in nxt or c < nxt[t][0]:
                        nxt[t] = (c, path + (u,))
            paths = nxt
            if not paths:
                return None

        best = None
        for total, (cost, path) in paths.items():
            last = target - total
            if last not in unit_set:
                continue
            if (ev[-1].get('dot') or ev[-1].get('triplet')) and abs(last/SCALE-ev[-1]['dur'])>TOL:
                continue
            c = cost + 0.5 * abs(last / SCALE - tail_guess)
            if not ev[-1].get('uncertain'):
                c += 1.25 * abs(last/SCALE - ev[-1]['dur'])
            if best is None or c < best[0]:
                best = (c, path + (last,))
        return [u / SCALE for u in best[1]] if best else None

    if allow_triplets and any(e.get('triplet') for e in ev):
        return _solve(ALL_UNITS, ALL_SET)
    return _solve(STD_UNITS, STD_SET)


def repair(rows, meter=4.0, k=None, allow_triplets=True):
    """Repair failing bars and return (fixups, notes).

    Each row may carry its own ``row['meter']`` for mixed-meter pieces!
    """
    if k is None:
        k = fit_scale(rows, meter)
    sys_k = fit_system_scales(rows, meter)

    fixups, notes = {}, []
    for idx, row in enumerate(rows):
        ev = _events(row)
        if not ev:
            continue
        bar_meter = float(row.get('meter', meter))
        durs = [e['dur'] for e in ev]
        total = sum(durs)
        if abs(total - bar_meter) <= TOL:
            continue

        local_k = sys_k.get((row.get('track', 1), row.get('page', 1), row.get('sys', 0)), k)
        est = estimate(row, bar_meter, local_k, allow_triplets=allow_triplets)
        if est is None and local_k != k:
            est = estimate(row, bar_meter, k, allow_triplets=allow_triplets)
        if est is None:
            notes.append({
                'index': idx, 'track': row.get('track',1), 'bar': row.get('num',idx+1), 'status': 'unresolved',
                'before': round(total, 3), 'after': None, 'meter': bar_meter,
            })
            continue
        fixups[idx] = est
        notes.append({
            'index': idx, 'track': row.get('track',1), 'bar': row.get('num',idx+1), 'status': 'repaired',
            'before': round(total, 3), 'after': round(sum(est), 3), 'meter': bar_meter,
        })
    return fixups, notes
