"""Numbered notation from positioned PDF text and RapidOCR text lines."""
import re
import unicodedata
from ..jianpu import parse_jianpu_text
from ..score_model import duration_to_quarters, meter_quarters

KEY = re.compile(r'1\s*=\s*([A-Ga-g][#b]?m?)')
METER = re.compile(r'(?<!\d)(\d{1,2})\s*/\s*(1|2|4|8|16|32)(?!\d)')
TEMPO = re.compile(r'(?:♩|q|bpm|tempo|速度)\s*[:=]\s*(\d{2,3})',re.I)
BODY = re.compile(r"[0-7 #b_.,'~\-|()\[\]v^=:;/*\s]+")
TRANSLATE = str.maketrans({'♯':'#','♭':'b','♮':'=','—':'-','–':'-','−':'-',
                           '‖':'|','│':'|','·':'.','’':"'",'′':"'",'。':'.'})


def _decorated(group, page):
    """Associate vector underlines and octave dots by horizontal position."""
    out = []
    for c in sorted(group,key=lambda c:c['x']):
        token = chr(c['cp'])
        if token in '01234567':
            sz, base = c['sz'], c['y']
            x = (c['x'] + c.get('x1',c['x']+.5*sz))/2
            underlines = {round(y,1) for l,y,r,b,_ in page.get('lines',[])
                          if abs(y-b)<.08*sz and min(l,r)<=x<=max(l,r)
                          and .02*sz < y-base < .38*sz}
            token = '_'*min(4,len(underlines)) + token
            for a, y, r, b in page.get('dots',[]):
                if abs((a+r)/2-x) > .29*sz or r-a > .26*sz:
                    continue
                offset = ((y+b)/2-base)/sz
                if -1.46 < offset < -.79:
                    token += "'"
                elif .12 < offset < .78:
                    token += ','
            if c.get('above'):
                prefix = token[:len(token)-len(token.lstrip('_'))]
                values = [token[len(prefix):], *reversed(c['above'])]
                token = prefix+'('+' '.join(values)+')'
        out.append(token)
    return ''.join(out)


def _chord_stacks(groups):
    """Attach vertically stacked chord digits to a barlined baseline.

    Requiring a marked lower row, unmarked upper rows and close x alignment
    avoids folding two successive lines of numbered music into one chord.
    """
    removed = set()
    for i, baseline in enumerate(groups):
        if not any(chr(c['cp']) in '|｜‖' for c in baseline):
            continue
        roots = [c for c in baseline if chr(c['cp']) in '1234567']
        if not roots:
            continue
        below = baseline[0]['y']
        for j in range(i-1, max(-1,i-7), -1):
            row = [c for c in groups[j] if not chr(c['cp']).isspace()]
            if not row or not all(chr(c['cp']) in '1234567' for c in row):
                break
            size = baseline[0]['sz']
            if not .65*size <= below-row[0]['y'] <= 1.33*size:
                break
            pairs = [(min(roots,key=lambda root:abs(root['x']-c['x'])),c) for c in row]
            if any(abs(root['x']-c['x']) > .26*size for root,c in pairs):
                break
            for root, c in pairs:
                root.setdefault('above',[]).append(chr(c['cp']))
            removed.add(j)
            below = row[0]['y']
    return [group for j,group in enumerate(groups) if j not in removed]


def _lines(data):
    for index, page in enumerate(data['pages'],1):
        groups = []
        for c in sorted(page['chars'],key=lambda c:(c['y'],c['x'])):
            if groups and abs(c['y']-groups[-1][0]['y']) < max(1.2,c['sz']*.22):
                groups[-1].append(c.copy())
            else:
                groups.append([c.copy()])
        for group in _chord_stacks(groups):
            yield index, _decorated(group,page)


def _parts(lines, ocr=False):
    initial, metadata, music = {}, {}, []
    pending = []
    for page, line in lines:
        line = unicodedata.normalize('NFKC',line).translate(TRANSLATE).strip()
        if ocr:
            line = re.sub(r'^[lI](?=\s*[0-7])|(?<=[0-7])[lI]$', '|', line)
            line = re.sub(r'^[lI]\s*=', '1=', line)
        if not line:
            continue
        prefix, sep, body = line.partition('|')
        key = KEY.search(prefix)
        time = METER.search(prefix)
        bpm = TEMPO.search(prefix)
        if key or bpm or METER.fullmatch(prefix.strip()):
            values = {}
            if key:
                values['key'] = '1='+key[1][0].upper()+key[1][1:]
            if time:
                values['meter'] = f'{time[1]}/{time[2]}'
            if bpm:
                values['tempo'] = 'q='+bpm[1]
            for name, value in values.items():
                if music and metadata.get(name) != value:
                    pending.append(('m=' if name=='meter' else '')+value)
                metadata[name] = value
            if not music:
                initial = metadata.copy()
            if not sep:
                continue
            line = '|'+body
        if (not BODY.fullmatch(line) or not re.search('[0-7]',line)
                or re.fullmatch(r'\d{1,2}', line) or re.fullmatch(r'\d+\s*/\s*\d+',line)):
            continue
        for bar in line.split('|'):
            if re.search('[0-7]',bar):
                music.append((page, ' '.join(pending+[bar.strip()])))
                pending = []
    return initial, music


def looks_like_jianpu(data, require_key=False):
    header, bars = _parts(_lines(data))
    return bool(bars and ('key' in header or
            not require_key and sum(len(re.findall('[0-7]',s)) for _,s in bars)>=4 and len(bars)>=2))


def from_lines(lines, page_count, overrides, ocr=False):
    header, bars = _parts(lines, ocr)
    if not bars or ocr and not ('key' in header or overrides.get('keySignature')):
        raise ValueError('No reliable numbered notation. Include the 1=C key header or choose the key.')
    notation = ' '.join(header.values())+'\n| '+' | '.join(bar for _,bar in bars)+' |'
    ts = overrides.get('timeSignature')
    if isinstance(ts,dict):
        ts = (ts['num'],ts['den'])
    score = parse_jianpu_text(notation,key_str=overrides.get('keySignature') or overrides.get('key'),
            time_sig=ts,tempo=overrides.get('tempo'),
            preset_key=overrides.get('presetKey') or overrides.get('preset') or 'bass_4_std',
            title=overrides.get('title') or 'Jianpu Score')
    tr, meta = score['tracks'][0], score['meta']
    diagnostics, repairs = [], []
    for i, (m,h) in enumerate(zip(tr['measures'],score['measures'])):
        amount = sum(duration_to_quarters(b['duration']) for b in m['beats'])
        target = meter_quarters(h['timeSignature'])
        problem = None
        if abs(amount-target) > .001:
            problem = dict(index=i,bar=i+1,track=1,status='unresolved',before=round(amount,3),
                           after=None,meter=target)
            repairs.append(problem)
        diagnostics.append(dict(bar=i+1,page=bars[i][0],track=1,events=len(m['beats']),
                             meter=target, notes=sum(len(b['notes']) for b in m['beats']),
                             confidence=.35 if problem else .55 if ocr else .82,rhythm=problem))
    return score,dict(dialect='ocr-jianpu' if ocr else 'jianpu', pages=page_count,
            bars=len(diagnostics), tracks=1, key=meta['keySignature'], title=meta['title'],
            tempo=meta['tempo'], meter=meta['timeSignature'], tuning=tr['tuning'],
            instrument=tr['name'], strings=len(tr['tuning']), notes=sum(d['notes'] for d in diagnostics),
            confidence=round(sum(d['confidence'] for d in diagnostics)/len(diagnostics),3),
            unresolvedBars=[r['bar'] for r in repairs], rhythmRepairs=repairs, repaired=repairs,
            warnings=[{'message':'Check graphical octave dots, chord stacks and rhythm markings.'}],
            barDiagnostics=diagnostics, extractedText=notation)


def parse(data, overrides=None):
    return from_lines(_lines(data),len(data['pages']),overrides or {})
