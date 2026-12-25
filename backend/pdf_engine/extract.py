# -*- coding: utf-8 -*-
"""Extract characters, grouped vector drawing paths, and metadata from a PDF."""
from io import BytesIO

import fitz

MUSIC_FONTS = ('GPBravuraRegular', 'Bravura', 'BravuraText', 'Leland', 'Maestro', 'Opus', 'Petrucci')


def extract(pdf_path):
    with fitz.open(pdf_path) as doc:
        if not doc.is_pdf or not len(doc):
            raise ValueError('Expected a nonempty PDF.')
        if doc.needs_pass:
            raise ValueError('Please supply an unlocked PDF.')
        return _extract(doc)


def _glyph_order(doc, xref):
    """Ghostscript can reassign every Emmentaler character in each subset.
    A text trace gives the actual glyph index, even with no ToUnicode map.
    """
    try:
        from fontTools.cffLib import CFFFontSet
        from fontTools.ttLib import TTFont
    except ImportError as exc:
        raise ValueError('Reading embedded Emmentaler fonts requires fontTools.') from exc
    _, ext, _, raw = doc.extract_font(xref)
    if ext == 'cff':
        font = CFFFontSet()
        font.decompile(BytesIO(raw), None)
        return font[0].charset
    if ext in ('otf', 'ttf'):
        with TTFont(BytesIO(raw)) as font:
            return font.getGlyphOrder()
    return ()


def _music_glyphs(doc, page, cache):
    orders = {}
    for xref, _, _, name, *_ in page.get_fonts():
        if 'Emmentaler' not in name:
            continue
        if xref not in cache:
            cache[xref] = _glyph_order(doc, xref)
        orders[name.split('+')[-1]] = cache[xref]
    if not orders:
        return []
    glyphs = []
    for run in page.get_texttrace():
        order = orders.get(run['font'].split('+')[-1])
        if not order:
            continue
        for _, gid, (x, y), box in run['chars']:
            if 0 < gid < len(order):
                glyphs.append(dict(name=order[gid], x=x, y=y, width=box[2]-box[0], size=run['size']))
    return glyphs


def _extract(doc):
    data = {
        'meta': dict(doc.metadata or {}),
        'pages': [],
        'page_count': len(doc),
        'has_images': False,
    }
    paths = []
    font_cache = {}

    for page in doc:
        rect = page.rect
        if page.get_images(full=False):
            data['has_images'] = True
        chars = []
        for block in page.get_text('rawdict',flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
            if block.get('type') != 0:
                continue
            for line in block.get('lines', []):
                for span in line.get('spans', []):
                    font_name = span.get('font', '')
                    # Subset codes also alias ordinary digits, spaces and labels.
                    if 'Emmentaler' in font_name:
                        continue
                    font_size = round(span.get('size', 0), 2)
                    for ch in span.get('chars', []):
                        bb = ch['bbox']
                        chars.append({
                            'x': round(ch['origin'][0], 3),
                            'y': round(ch['origin'][1], 3),
                            'x0': round(bb[0], 2), 'x1': round(bb[2], 2),
                            'y0': round(bb[1], 2), 'y1': round(bb[3], 2),
                            'f': font_name,
                            'sz': font_size,
                            'cp': ord(ch['c']),
                        })

        rects, lines, dots, page_paths = [], [], [], []
        for g in page.get_drawings():
            fill, width = g.get('fill'), g.get('width')
            items = []
            for it in g['items']:
                if it[0] == 're':
                    r = it[1]
                    rects.append([round(r.x0, 2), round(r.y0, 2),
                                  round(r.x1, 2), round(r.y1, 2), fill is not None])
                    items.append(['re', round(r.x0, 2), round(r.y0, 2),
                                  round(r.x1, 2), round(r.y1, 2)])
                elif it[0] == 'l':
                    a, b = it[1], it[2]
                    lines.append([round(a.x, 2), round(a.y, 2),
                                  round(b.x, 2), round(b.y, 2), width])
                    items.append(['l', round(a.x, 2), round(a.y, 2),
                                  round(b.x, 2), round(b.y, 2)])
                elif it[0] == 'c':
                    pts = [(round(it[i].x, 2), round(it[i].y, 2)) for i in range(1, 5)]
                    items.append(['c', [list(p) for p in pts]])
            r = g['rect']
            if (fill is not None and .25 < r.width < 6 and .7*r.width < r.height < 1.4*r.width
                    and len(items)==4 and all(it[0]=='c' for it in items)):
                dots.append((r.x0,r.y0,r.x1,r.y1))
            page_paths.append({
                'bbox': [round(r.x0, 2), round(r.y0, 2),
                         round(r.x1, 2), round(r.y1, 2)],
                'w': width, 'fill': fill, 'items': items,
            })

        data['pages'].append({
            'width': round(rect.width, 2),
            'height': round(rect.height, 2),
            'chars': chars,
            'music': _music_glyphs(doc, page, font_cache),
            'rects': rects,
            'lines': lines,
            'dots': dots,
        })
        paths.append(page_paths)

    return data, paths


def has_music_font(data):
    """Return True if PDF carries embedded SMuFL / notation font glyphs."""
    for p in data['pages']:
        for c in p['chars']:
            f = c['f']
            if f in MUSIC_FONTS or 'Bravura' in f or 'Leland' in f or (0xE0A0 <= c['cp'] <= 0xE500):
                return True
    return False


def has_gp_bravura(data):
    return any(c['f'] == 'GPBravuraRegular' for p in data['pages'] for c in p['chars'])


def render_page_png_bytes(pdf_path, page_index=0, dpi=140):
    with fitz.open(pdf_path) as doc:
        if not 0 <= page_index < len(doc):
            raise ValueError('Preview page is outside the PDF.')
        page = doc[page_index]
        zoom = min(dpi/72, 3200/max(page.rect.width,page.rect.height))
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom,zoom), alpha=False, colorspace=fitz.csRGB)
        return pix.tobytes('png')
