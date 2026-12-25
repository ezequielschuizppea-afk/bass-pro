# -*- coding: utf-8 -*-
"""Bidirectional Jianpu (简谱 / Numbered Musical Notation) <-> Staff / TAB Engine.

Features:
  1. midi_to_jianpu(midi, key_name, octave_ref):
     Converts any MIDI pitch into Jianpu degree (1..7), accidental ('#', 'b', ''),
     and octave offset (+2, +1, 0, -1, -2). Automatically chooses smart sharp/flat
     spelling for the target key signature.
  2. track_to_jianpu_text(score, track_index, target_key):
     Exports an authentic, human-readable Jianpu notation string (movable-Do or fixed-Do)
     with barlines, underlines ('_' for 8th, '__' for 16th), sustain dashes ('-'),
     augmentation dots ('.'), octave marks ("'" high, "," low), ties, chords, lyrics.
  3. parse_jianpu_text(text, key_str, time_sig, tempo, preset_key, base_octave, title, artist):
     Parses flexible Jianpu text syntax into a full canonical Bass Pro Score,
     automatically generating both Standard 5-line Staff pitches AND optimal TAB fingerings!

Supported Jianpu text syntax examples:
  1=C 4/4 ♩=100
  | 1 2 3 4 | 5 - 5 - | _6 _6 _5 _5 4. _3 | 2 - - - |
  | 1' 0 7, 6, | #4 __5__6__7__1' 5 - | (1,3,5) - 0 0 |
  Suffix modifiers on notes:
    ' or ^  : octave up (repeatable, e.g. 1'' = +2)
    , or v  : octave down (repeatable, e.g. 5,, = -2)
    .       : dotted rhythm (1. = dotted quarter)
    ~       : tied to previous note
  Prefix modifiers:
    # / ♯   : sharp
    b / ♭   : flat
    = / ♮   : natural
    _       : single underline (eighth note), __ double (16th), ___ triple (32nd)
    -       : sustain dash (adds 1 beat to previous note)
    0       : rest
    /2 /4   : alternative shorthand duration (1/2 = eighth, 1/4 = sixteenth, 1*2 = half)
    (1 3 5) or [1,3,5] : chord (stacked simultaneous notes)
"""
import re
from .score_model import (
    KEY_SIGNATURES, JIANPU_KEY_TO_NAME, create_empty_score,
    refinger_track, duration_to_quarters, new_id, split_duration,
)

# Semitone offsets for major scale degrees 1..7
MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
# Map semitone offset 0..11 to (degree 1..7, accidental)
SEMITONE_TO_DEGREE_SHARP = {
    0: (1, ''), 1: (1, '#'), 2: (2, ''), 3: (2, '#'), 4: (3, ''),
    5: (4, ''), 6: (4, '#'), 7: (5, ''), 8: (5, '#'), 9: (6, ''),
    10: (6, '#'), 11: (7, ''),
}
SEMITONE_TO_DEGREE_FLAT = {
    0: (1, ''), 1: (2, 'b'), 2: (2, ''), 3: (3, 'b'), 4: (3, ''),
    5: (4, ''), 6: (5, 'b'), 7: (5, ''), 8: (6, 'b'), 9: (6, ''),
    10: (7, 'b'), 11: (7, ''),
}


def resolve_key_info(key_name_or_letter):
    k = (key_name_or_letter or 'CMajor').strip()
    k = k.replace('♯', '#').replace('♭', 'b')
    if k.startswith('1='):
        k = k[2:].strip()
    k = k[0].upper() + k[1:] if k else k
    if k in KEY_SIGNATURES:
        return k, KEY_SIGNATURES[k]
    mapped = JIANPU_KEY_TO_NAME.get(k)
    if mapped and mapped in KEY_SIGNATURES:
        return mapped, KEY_SIGNATURES[mapped]
    return 'CMajor', KEY_SIGNATURES['CMajor']


def default_base_octave(tuning=None, clef='treble'):
    """Pick a clean center octave for Jianpu so notes need minimal dots."""
    if clef == 'bass' or (tuning and sum(tuning) / len(tuning) < 44):
        return 2   # C2..B2 = MIDI 36..47
    if clef == 'treble_8vb':
        return 3   # C3..B3 = MIDI 48..59
    return 4       # C4..B4 = MIDI 60..71


def midi_to_jianpu(midi, key_name='CMajor', base_octave=4):
    """Convert a MIDI pitch to {degree, accidental, octaveOffset, tonicMidi}."""
    _, info = resolve_key_info(key_name)
    tonic_pc = info['tonic']
    # Adjust tonic_midi to sit in base_octave (C4=60, C2=36, etc.)
    tonic_midi = (base_octave + 1) * 12 + tonic_pc
    # If tonic is high (G, A, B), drop if needed for nicer bass/guitar range? Keep consistent.
    rel = midi - tonic_midi
    octave_offset = rel // 12
    pc = rel % 12
    table = SEMITONE_TO_DEGREE_FLAT if info['fifths'] < 0 else SEMITONE_TO_DEGREE_SHARP
    degree, accidental = table[pc]
    return {
        'degree': degree,
        'accidental': accidental,
        'octave': octave_offset,
        'midi': midi,
    }


def jianpu_to_midi(degree, accidental='', octave=0, key_name='CMajor', base_octave=4):
    """Convert Jianpu degree/accidental/octave to MIDI pitch."""
    if degree < 1 or degree > 7:
        return None
    _, info = resolve_key_info(key_name)
    tonic_midi = (base_octave + 1) * 12 + info['tonic']
    semi = MAJOR_SCALE[degree - 1]
    if accidental in ('#', '♯'):
        semi += 1
    elif accidental in ('b', '♭'):
        semi -= 1
    elif accidental in ('x', '##'):
        semi += 2
    elif accidental == 'bb':
        semi -= 2
    return max(0, min(127, tonic_midi + octave * 12 + semi))


def _format_jianpu_note(note, key_name, base_octave):
    jp = midi_to_jianpu(note['midi'], key_name, base_octave)
    octave = jp['octave']
    marks = "'" * octave if octave >= 0 else ',' * -octave
    return jp['accidental'] + str(jp['degree']) + marks + ('~' if note.get('type') == 'tie' else '')


def _format_beat(beat, key_name, octave):
    d = beat.get('duration') or {'value': 4}
    val = int(d.get('value', 4))
    notes = [] if beat.get('isRest') else sorted(beat.get('notes', []), key=lambda n: n['midi'])
    pitches = [_format_jianpu_note(n, key_name, octave) for n in notes]
    if len(pitches) > 1:
        # Reserve commas in chords for separators so "(1, 3, 5)" and a
        # chord with two low tones have distinct, reversible spellings.
        pitches = [p.replace(',', 'v') for p in pitches]
    token = '0' if not pitches else pitches[0] if len(pitches) == 1 else '(' + ' '.join(pitches) + ')'
    dots = '..' if d.get('doubleDotted') else '.' if d.get('dotted') else ''
    tup = d.get('tuplet')
    if val < 4 and not tup and len(dots) <= 1:
        token += ' -' * (round(duration_to_quarters(d)) - 1)
    else:
        prefix = '_' * max(0, val.bit_length() - 3)
        token = prefix + token + (f'*{4 // val}' if val < 4 else '') + dots
        if tup:
            token += f'@{tup["enters"]}:{tup["times"]}'
    if beat.get('lyrics'):
        token += ' {' + beat['lyrics'].replace('}', '）').replace('|', '¦').replace('\n', ' ') + '}'
    return token


def track_to_jianpu_text(score, track_index=0, target_key=None):
    """Spell pitches in a chosen movable-Do key without transposing their sound."""
    tracks = score.get('tracks', [])
    if not tracks:
        return ''
    if not 0 <= track_index < len(tracks):
        raise ValueError('Invalid track index')
    tr = tracks[track_index]
    meta = score.get('meta', {})
    key_name, key_info = resolve_key_info(_checked_key(target_key) if target_key else meta.get('keySignature', 'CMajor'))
    ts = meta.get('timeSignature') or {'num': 4, 'den': 4}
    tempo = meta.get('tempo', 120)
    title = meta.get('title', 'Untitled')
    artist = meta.get('artist', '')
    octave = tr.get('jianpuBaseOctave', default_base_octave(tr.get('tuning'), tr.get('clef')))
    lines = [
        f'# {title}' + (f' - {artist}' if artist else ''),
        f'1={key_info["jianpu"]}  {ts["num"]}/{ts["den"]}  ♩={tempo}  octave={octave}  ({tr.get("name", "Track")})',
        '',
    ]
    bars = []
    for mi, m in enumerate(tr.get('measures', [])):
        tokens = []
        mh = score['measures'][mi] if mi < len(score.get('measures', [])) else {}
        if not target_key and mh.get('keySignature') and mh['keySignature'] != key_name:
            key_name, key_info = resolve_key_info(mh['keySignature'])
            tokens.append(f'1={key_info["jianpu"]}')
        if mh.get('timeSignature') and mh['timeSignature'] != ts:
            ts = mh['timeSignature']
            tokens.append(f'm={ts["num"]}/{ts["den"]}')
        if mh.get('tempo') and mh['tempo'] != tempo:
            tempo = mh['tempo']
            tokens.append(f'♩={tempo}')
        marker = (mh.get('marker') or {}).get('title')
        if marker:
            marker = marker.replace(']', '）').replace('|', '¦').replace('\n', ' ')
            if re.fullmatch(r"[#b=0-7,;\s'~^v]+", marker):
                marker = '!' + marker
            tokens.append(f'[{marker}]')
        for bi, b in enumerate(m.get('beats', [])):
            if b.get('tempo') and b['tempo'] != tempo and (bi or not mh.get('tempo')):
                tempo = b['tempo']
                tokens.append(f'♩={tempo}')
            tokens.append(_format_beat(b, key_name, octave))
        bars.append(' '.join(tokens))
    for i in range(0, len(bars), 4):
        lines.append('| ' + ' | '.join(bars[i:i + 4]) + ' |')
    return '\n'.join(lines)


_TRANSLATION = str.maketrans('♯♭♮＇，．–—−＿（）～‖｜’′', "#b=',.---_()~||''")
_PITCH = re.compile(r"(?P<acc>##|bb|[#b=]?)(?P<digit>[0-7])(?P<oct>['^,v]*)(?P<tie>~?)")
_TOKEN = re.compile(
    r"(?P<prefix>_{0,5})(?P<note>\([^()]*\)|\[[^\]]*\]|(?:##|bb|[#b=]?)[0-7])"
    r"(?P<marks>['^,v~.]*)(?P<scale>/16|/8|/4|/2|\*2|\*4)?"
    r"(?P<suffix>[.~]*)(?:@(?P<enters>\d{1,2}):(?P<times>\d{1,2}))?"
)
_KEY = re.compile(r'1\s*=\s*([A-Ga-g][#b]?m?)')
_METER = re.compile(r'(?:m\s*=\s*)?(\d{1,2})\s*/\s*(\d{1,2})')
_TEMPO = re.compile(r'(?:♩|bpm|q|tempo|速度)\s*[=:]\s*(\d{1,4})', re.I)
_OCTAVE = re.compile(r'octave\s*=\s*(-?\d)', re.I)


def _checked_key(key):
    key = re.sub(r'^1\s*=\s*', '', key.strip()).replace('♯', '#').replace('♭', 'b')
    key = key[0].upper() + key[1:] if key else key
    if key not in KEY_SIGNATURES and key not in JIANPU_KEY_TO_NAME:
        raise ValueError(f'Unknown Jianpu key: {key}')
    return resolve_key_info(key)[0]


def _checked_meter(sig):
    if isinstance(sig, dict):
        sig = (sig['num'], sig['den'])
    elif isinstance(sig, str):
        sig = sig.split('/')
    n, d = map(int, sig)
    if not 1 <= n <= 64 or d not in (1, 2, 4, 8, 16, 32, 64):
        raise ValueError(f'Invalid meter {n}/{d}')
    return n, d


def _checked_tempo(value):
    bpm = int(value)
    if not 1 <= bpm <= 1000:
        raise ValueError('Tempo must be 1–1000 BPM')
    return bpm


def _parse_token(match, key, octave):
    marks = match['marks'] + match['suffix']
    note = match['note']
    dots = marks.count('.')
    value = 4 << len(match['prefix'])
    if match['scale']:
        factor = int(match['scale'][1:])
        value = value * factor if match['scale'][0] == '/' else value // factor
    if dots > 2 or value > 128:
        raise ValueError(f'Unsupported duration: {match[0]}')
    duration = {'value': value, 'dotted': dots == 1}
    if dots == 2:
        duration['doubleDotted'] = True
    if match['enters']:
        a, b = int(match['enters']), int(match['times'])
        if min(a, b) < 1:
            raise ValueError('Invalid tuplet')
        duration['tuplet'] = {'enters': a, 'times': b}
    if note[0] in '([':
        inner = note[1:-1].strip()
        # "1,3,5" uses punctuation, "1, 3 5" uses spaces and
        # retains the trailing comma on the low root.
        if re.fullmatch(r"[^,;\s]+(?:,\s*[^,;\s]+)+", inner):
            parts = re.split(r',\s*', inner)
        else:
            parts = re.split(r'[\s;]+', inner)
    else:
        parts = [note]
    if len(parts) > 128:
        raise ValueError('Chord too large')
    notes = []
    for part in parts:
        p = _PITCH.fullmatch(part)
        if not p:
            raise ValueError(f'Invalid chord tone: {part}')
        if p['digit'] == '0':
            continue
        shift = p['oct'] + marks
        delta = sum(shift.count(c) for c in "'^") - sum(shift.count(c) for c in ',v')
        midi = jianpu_to_midi(int(p['digit']), p['acc'], delta, key, octave)
        notes.append({'midi': midi, 'string': len(notes) + 1, 'fret': midi, 'velocity': 96,
                      'type': 'tie' if p['tie'] or '~' in marks else 'normal'})
    return {'id': new_id('b'), 'duration': duration, 'isRest': not notes, 'notes': notes}


def _sustain(beats, previous, quarters):
    """Extend a run of dashes without introducing unnecessary reattacks."""
    if not beats:
        source = previous or {'isRest': True, 'notes': []}
        durations = list(split_duration(quarters))
    else:
        source = beats.pop()
        durations = list(split_duration(duration_to_quarters(source['duration']) + quarters))
        beats.append({**source, 'duration': durations.pop(0)})
    for d in durations:
        notes = [{**n, 'type': 'tie'} for n in source['notes']]
        beats.append({'id': new_id('b'), 'duration': d, 'isRest': not notes, 'notes': notes})


def parse_jianpu_text(text, key_str=None, time_sig=None, tempo=None,
                      preset_key='bass_4_std', base_octave=None,
                      title='Jianpu Score', artist=''):
    """Accept whitespace, compact notation, chord stacks and inline directives."""
    if not isinstance(text, str) or len(text) > 500000:
        raise ValueError('Expected Jianpu text up to 500000 characters')
    initial, bars = {}, []
    lines = text.strip().splitlines()
    for raw in lines:
        line = raw.strip().lstrip('\ufeff').translate(_TRANSLATION)
        if not line:
            continue
        if line.startswith('#') and not re.match(r'^#{1,2}[1-7]', line):
            head, _, by = line.lstrip('#').strip().partition(' - ')
            if not title or title == 'Jianpu Score':
                title = head
            artist = artist or by
            continue
        pre, sep, body = line.partition('|')
        pre = pre.strip()
        header = _KEY.match(pre) or _TEMPO.match(pre) or ((sep or len(lines) > 1) and _METER.fullmatch(pre)) or (
            _METER.match(pre) and _TEMPO.search(pre))
        if header and not bars:
            while pre:
                for k, pattern in [('key', _KEY), ('ts', _METER), ('tempo', _TEMPO), ('octave', _OCTAVE)]:
                    m = pattern.match(pre)
                    if m:
                        initial[k] = m.groups() if k == 'ts' else m[1]
                        pre = pre[m.end():].lstrip()
                        break
                else:
                    break
            if 'octave' in initial and pre.startswith('('):
                pre = ''
            if not pre and not sep:
                continue
            line = pre + sep + body
        bars.extend(x.strip() for x in line.split('|') if x.strip())

    if not bars:
        raise ValueError('No Jianpu notes or rests found')
    if len(bars) > 10000:
        raise ValueError('Too many bars')
    key = _checked_key(key_str or initial.get('key', 'C'))
    ts = _checked_meter(time_sig or initial.get('ts', (4, 4)))
    bpm = _checked_tempo(tempo if tempo is not None else initial.get('tempo', 100))
    score = create_empty_score(title=title, preset_key=preset_key, bars=1, tempo=bpm, time_sig=ts, key_sig=key)
    score['meta'].update(artist=artist, subtitle=f'简谱转换 (1={KEY_SIGNATURES[key]["jianpu"]})')
    score['measures'] = []
    tr = score['tracks'][0]
    tr['measures'] = []
    octave = int(base_octave if base_octave is not None else
                 initial.get('octave', default_base_octave(tr['tuning'], tr['clef'])))
    if not -1 <= octave <= 9:
        raise ValueError('Invalid base octave')
    tr['jianpuBaseOctave'] = octave
    previous = None
    pending = {}
    for bar in bars:
        beats = []
        i = 0
        next_tempo = None
        while i < len(bar):
            if bar[i].isspace() or bar[i] in ':;':
                i += 1
                continue
            directive = _KEY.match(bar, i)
            if directive:
                key = _checked_key(directive[1])
                i = directive.end()
                continue
            directive = _METER.match(bar, i) if bar[i] == 'm' else None
            if directive:
                ts = _checked_meter(directive.groups())
                i = directive.end()
                continue
            directive = _TEMPO.match(bar, i)
            if directive:
                new_tempo = _checked_tempo(directive[1])
                if beats:
                    next_tempo = new_tempo
                else:
                    pending['tempo'] = new_tempo
                i = directive.end()
                continue
            if bar[i] == '-':
                dashes = 0
                while i < len(bar) and (bar[i] == '-' or bar[i].isspace()):
                    dashes += bar[i] == '-'
                    i += 1
                _sustain(beats, previous, dashes)
                continue
            if bar[i] == '{' and beats:
                end = bar.find('}', i + 1)
                if end < 0:
                    raise ValueError('Unclosed lyric')
                beats[-1]['lyrics'] = bar[i + 1:end]
                i = end + 1
                continue
            m = _TOKEN.match(bar, i)
            if not m:
                raise ValueError(f'Bar {len(score["measures"]) + 1}: invalid notation near {bar[i:i + 12]!r}')
            i = m.end()
            if m['note'].startswith('[') and not re.fullmatch(r"[#b=0-7,;\s'~^v]+", m['note'][1:-1]):
                pending['marker'] = {'title': m['note'][1:-1].lstrip('!'), 'color': tr['color']}
                continue
            beat = _parse_token(m, key, octave)
            if next_tempo:
                beat['tempo'] = next_tempo
                next_tempo = None
            beats.append(beat)
            if len(beats) > 4096:
                raise ValueError('Too many beats in one bar')
        if not beats:
            continue
        previous = beats[-1]
        num = len(score['measures']) + 1
        score['measures'].append({'number': num, 'keySignature': key,
                                  'timeSignature': {'num': ts[0], 'den': ts[1]}, **pending})
        tr['measures'].append({'number': num, 'beats': beats})
        pending = {}
    if not score['measures']:
        raise ValueError('No Jianpu notes or rests found')
    score['tracks'][0] = refinger_track(tr)
    return score


# Built-in Jianpu example templates for instant testing
JIANPU_EXAMPLES = [
    {
        'id': 'twinkle',
        'name': '小星星 (C大调 4/4)',
        'key': 'C',
        'timeSig': '4/4',
        'tempo': 108,
        'preset': 'guitar_6_std',
        'text': '# 小星星\n1=C  4/4  ♩=108\n| 1 1 5 5 | 6 6 5 - | 4 4 3 3 | 2 2 1 - |\n| 5 5 4 4 | 3 3 2 - | 5 5 4 4 | 3 3 2 - |\n| 1 1 5 5 | 6 6 5 - | 4 4 3 3 | 2 2 1 - |',
    },
    {
        'id': 'ode_to_joy',
        'name': '欢乐颂 (G大调 4/4)',
        'key': 'G',
        'timeSig': '4/4',
        'tempo': 116,
        'preset': 'bass_4_std',
        'text': '# 欢乐颂 (贝斯版)\n1=G  4/4  ♩=116\n| 3 3 4 5 | 5 4 3 2 | 1 1 2 3 | 3. _2 2 - |\n| 3 3 4 5 | 5 4 3 2 | 1 1 2 3 | 2. _1 1 - |\n| 2 2 3 1 | 2 _3_4 3 1 | 2 _3_4 3 2 | 1 2 5, - |\n| 3 3 4 5 | 5 4 3 2 | 1 1 2 3 | 2. _1 1 - |',
    },
    {
        'id': 'bass_walk',
        'name': '流行贝斯 Walking Line (F大调)',
        'key': 'F',
        'timeSig': '4/4',
        'tempo': 92,
        'preset': 'bass_4_std',
        'text': '# Walking Bass Groove\n1=F  4/4  ♩=92\n| 1 _1 _3 5 | 6 _6 _5 3 | 4 _4 _6 1\' | 5. _4 3 2 |\n| 1 3 5 b7 | 6 5 4 #4 | 5 3 2 5, | 1 - 0 0 |',
    },
    {
        'id': 'canghai',
        'name': '沧海一声笑 (五声调式 D大调)',
        'key': 'D',
        'timeSig': '4/4',
        'tempo': 96,
        'preset': 'guitar_6_std',
        'text': '# 沧海一声笑\n1=D  4/4  ♩=96\n| 6 5 _3 _2 1 | 3 2 1 _6, _5, | 5, 6, 5, 6, | 1 2 3 5 |\n| 6 5 _3 _2 1 | 3 2 1 _6, _5, | 5, - - - | 5, 0 0 0 |',
    },
]
