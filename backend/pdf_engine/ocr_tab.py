"""Conservative OCR of frets on straight, horizontal scanned TAB rules.

Only the rule positions, bar boundaries and high-confidence fret tokens
are recovered here. The ordinary vector importer handles timing and review.
"""
import re
from statistics import median
from .geometry import _line_groups


def _runs(values, gap=1):
    import numpy as np
    if not len(values):
        return []
    return [(int(block[0]), int(block[-1])+1)
            for block in np.split(values,np.where(np.diff(values)>gap)[0]+1)]


def _frets(pixels, ink, yc, gap, start, end, recognize):
    import numpy as np
    top = max(0,round(yc-.51*gap))
    bottom = min(len(ink),round(yc+.51*gap))
    crop = pixels[top:bottom,start:end].copy()
    mark = ink[top:bottom,start:end].copy()
    # Remove long horizontal rules while retaining the vertical stroke of a
    # digit which crosses a rule. Isolated fragments are too small to OCR.
    for a,b in _runs(np.where(mark.mean(axis=1)>.32)[0]):
        if a==0 or b==len(mark):
            continue
        crossed = mark[a-1] & mark[b]
        mark[a:b] = crossed
        crop[a:b] = np.where(crossed,0,255)
    cols = np.where(mark.sum(axis=0) >= max(2,.08*gap))[0]
    for a,b in _runs(cols, max(2,round(.38*gap))):
        if not .13*gap <= b-a <= 2.4*gap:
            continue
        ys = np.where(mark[:,a:b].any(axis=1))[0]
        y0, y1 = int(ys[0]), int(ys[-1])+1
        if not .45*gap <= y1-y0 <= gap:
            continue
        pad = max(2,round((y1-y0)*.2))
        word, prob = recognize(np.pad(crop[y0:y1,a:b], pad, constant_values=255))
        if prob < .7 or not re.fullmatch(r'(?:[Xx]|\d{1,2}|\(\d{1,2}\))',word):
            continue
        digits = word.strip('()')
        if digits.isdecimal() and int(digits)>36:
            continue
        yield start+a, start+b, word, prob


def scan(pixels, zoom, recognize):
    import numpy as np
    ink = pixels < min(208., np.median(pixels)*.88)
    lines = []
    for a,b in _runs(np.where(ink.mean(axis=1)>.29)[0]):
        if b-a > 4*zoom:
            continue
        xs = np.where(ink[a:b].any(axis=0))[0]
        y = (a+b-1)/2/zoom
        lines.append((int(xs[0])/zoom,y,int(xs[-1])/zoom,y,.3))
    page = {'lines':lines,'chars':[]}
    confidence = []
    groups = _line_groups(page)
    for i,(rules, segments) in enumerate(groups):
        gap = zoom*median(v-u for u,v in zip(rules,rules[1:]))
        if gap < 10:
            continue
        left, right = round(segments[0][0]*zoom), round(segments[-1][1]*zoom)+1
        a,b = round(rules[0]*zoom),round(rules[-1]*zoom)
        for x,end in _runs(np.where(ink[a:b].mean(axis=0)>.94)[0]):
            if left < x < right:
                cx = (x+end-1)/2/zoom
                lines.append((cx,rules[0],cx,rules[-1],.5))
        # Keep barlines from the upper staff, but do not read its noteheads
        # as digits. A five-string TAB must have wider spacing than the staff.
        if len(rules)==5:
            above = groups[i-1][0] if i else []
            if (len(above)!=5 or rules[0]-above[0] > 12*gap/zoom or
                    gap < (above[-1]-above[0])*zoom*.29):
                continue
        for y in rules:
            for x,end,token,prob in _frets(pixels,ink,y*zoom,gap,left,right,recognize):
                advance = (end-x)/len(token)/zoom
                for j,letter in enumerate(token):
                    pos = x/zoom+j*advance
                    page['chars'].append(dict(cp=ord(letter), f='RapidOCR', sz=gap/zoom,
                                              x=pos,x0=pos,x1=pos+advance,y=y+.36*gap/zoom))
                confidence.append(prob)
    return page, confidence
