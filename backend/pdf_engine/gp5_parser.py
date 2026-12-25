"""Map Bravura / SMuFL glyphs to normalized events. See reference/LICENSE."""
HEADS = {0xE0A2: 4., 0xE0A3: 2., 0xE0A4: 1., 0xE0A9: 1., 0xE0DB: 1.,
         0x1D15D: 4., 0x1D15E: 2., 0x1D15F: 1., 0x1D160: .5,
         0x2669: 1., 0x266A: .5, 0x25CF: 1.}
ACCIDENTALS = {0xE260: -1, 0xE261: 0, 0xE262: 1, 0xE263: 2, 0xE264: -2,
               0x266D: -1, 0x266E: 0, 0x266F: 1, ord('#'): 1, ord('b'): -1}


def symbols(page, system):
    top, bottom = system['staff'][0], system['staff'][-1]
    step = system['step']
    out = []
    for c in page['chars']:
        x, y, cp = c['x'], c['y'], c['cp']
        if not top-4*step <= y <= bottom+3.5*step:
            continue
        # SMuFL places the origin at the note's left, vertically centred.
        if cp in HEADS:
            out.append(dict(k='n', x=x+.55*step, y=y, dur=HEADS[cp],
                            dead=cp == 0xE0A9, harmonic=cp == 0xE0DB))
        elif 0xE4E3 <= cp <= 0xE4E9:
            out.append(dict(k='r', x=x, y=y, dur=4./(2**(cp-0xE4E3))))
        elif cp in (0xE1E7, 0x1D16D, 0xB7, ord('.')):
            out.append(dict(k='dot', x=x, y=y))
        elif 0xE240 <= cp <= 0xE247:
            out.append(dict(k='flag', x=x, y=y, levels=1+(cp-0xE240)//2))
        elif cp in ACCIDENTALS and top-step <= y <= bottom+step:
            out.append(dict(k='acc', x=x, y=y, alter=ACCIDENTALS[cp]))
        elif cp in (0xE062, 0x1D122):
            out.append(dict(k='bass', x=x, y=y))
        elif cp in (0xE050, 0x1D11E):
            out.append(dict(k='treble', x=x, y=y))
        elif 0xE080 <= cp <= 0xE089:
            out.append(dict(k='digit', x=x, y=y, value=cp-0xE080))
        elif cp in (0xE08A, 0xE08B):
            out.append(dict(k='meter', x=x, y=y, value=(4,4) if cp==0xE08A else (2,2)))
        elif cp in (0xE040, 0xE041):
            out.append(dict(k='repeatOpen' if cp==0xE040 else 'repeatClose', x=x, y=y))
    return out


def stem_lines(events, step):
    """Identify strokes attached to a notehead at one end.

    A beamed note on an outside staff line can have a stem spanning the
    entire staff. Its length alone cannot distinguish it from a barline.
    """
    stems = set()
    for event in events:
        stem = event.get('stem')
        if not stem:
            continue
        x, top, bottom = stem
        if any(.3*step <= abs(h['x']-x) <= .8*step and
               min(abs(h['y']-top), abs(h['y']-bottom)) < .47*step
               for h in event['heads']):
            stems.add(stem)
    return stems


def parse_bars(data, paths, meter=4.0):
    from .vector import read_rows
    return read_rows(data, paths, 'gp5', meter)


def guess(data, rows, paths=None):
    from .vector import metadata
    return metadata(data, rows, 'gp5')
