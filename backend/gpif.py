"""GP6–8 import. A GPIF note/beat ID names a reusable template, not an
occurrence. Resolve pitch, staff and ties only while following master bar refs.
"""
from collections import defaultdict
from itertools import count
import io
import math
import os
import re
import xml.etree.ElementTree as ET
import zipfile

from .audio_store import detect_audio_mime
from .score_model import (FIFTHS_TO_KEY, TRACK_COLORS, auto_fingering_sequence, combine_voices,
                          default_clef_for_tuning, new_id, refinger_track)

_SCORE_ENTRY = 'Content/score.gpif'
_VALUES = {'Whole': 1, 'Half': 2, 'Quarter': 4, 'Eighth': 8,
           '16th': 16, '32nd': 32, '64th': 64, '128th': 128}
_DYNAMICS = {'PPP': 16, 'PP': 32, 'P': 48, 'MP': 64, 'MF': 80,
             'F': 96, 'FF': 112, 'FFF': 127}
_SLIDES = ('shift', 'legato', 'outDown', 'outUp', 'inBelow', 'inAbove')

# GP6 stores a kit element and playing variation instead of a MIDI number.
# Order: kick, snare, cowbells, toms, hats, crashes, splash, ride, china.
_GP6_KIT = (36, 38, 56, 56, 56, 43, 45, 47, 48, 50, 42, 44, 57, 49, 55, 51, 52)
_GP6_VARIANTS = {(1, 1): 40, (1, 2): 37, (10, 1): 46, (10, 2): 46,
                 (15, 1): 59, (15, 2): 53}


def _text(el, path, default=''):
    if el is None:
        return default
    return (el.findtext(path) or '').strip() or default


def _pitch(value, location):
    try:
        pitch = int(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f'{location}: invalid MIDI pitch') from exc
    if not 0 <= pitch <= 127:
        raise ValueError(f'{location}: pitch {pitch} must be in MIDI range 0–127')
    return pitch


def _enabled(el):
    if el is None:
        return False
    return (el.findtext('Enable') or el.text or '').strip().lower() not in ('false', '0', 'off')


def _rhythm(r):
    rid = r.get('id')
    dots = r.find('AugmentationDot')
    ndots = int(dots.get('count', '1')) if dots is not None else 0
    dur = {'value': _VALUES.get(_text(r, 'NoteValue'), 4), 'dotted': ndots == 1}
    if ndots > 1:
        dur['doubleDotted'] = True
    tup = r.find('PrimaryTuplet')
    if tup is not None:
        try:
            enters, times = int(tup.get('num')), int(tup.get('den'))
        except (ValueError, TypeError) as exc:
            raise ValueError(f'Rhythm {rid}: invalid GPIF tuplet') from exc
        if not 1 <= enters <= 128 or not 1 <= times <= 128:
            raise ValueError(f'Rhythm {rid}: invalid GPIF tuplet {enters}:{times}')
        dur['tuplet'] = {'enters': enters, 'times': times}
    return dur


def _bend(props):
    # GP encodes horizontal offsets as percentages, vertical values in
    # 1/50-semitone units. Keep both middle offsets for plateau shapes.
    def value(name, default=0):
        raw = float(_text(props.get('Bend' + name), 'Float', default))
        if not math.isfinite(raw):
            raise ValueError('Invalid GPIF bend point')
        return raw

    origin = value('OriginValue')
    dest = value('DestinationValue')
    middle = value('MiddleValue', dest)
    points = [(value('OriginOffset'), origin)]
    if 'BendMiddleValue' in props:
        points.extend([(value('MiddleOffset1', 50), middle), (value('MiddleOffset2', 50), middle)])
    points.append((value('DestinationOffset', 100), dest))
    peak = max(origin, middle, dest)
    shape = 'release' if dest < peak else 'prebend' if origin else 'bend'
    return {'type': shape, 'semitones': peak / 50,
            'points': [{'offset': x / 100, 'semitones': y / 50} for x, y in sorted(set(points))]}


def _note_template(note):
    nid = note.get('id')
    props = {p.get('name'): p for p in note.findall('Properties/Property')}
    fx = {}
    src = {'effect': fx}
    if 'String' in props:
        src['string'] = int(_text(props['String'], 'String', '0'))
    if 'Fret' in props:
        fret_val = int(_text(props['Fret'], 'Fret', '0'))
        if not -127 <= fret_val <= 127:
            raise ValueError(f'Note {nid}: invalid fret')
        src['fret'] = fret_val
    for tag in ('Midi', 'MidiNumber'):
        if tag in props:
            p = props[tag]
            src['midi'] = _pitch(_text(p, 'Number') or _text(p, 'Midi') or p.text, f'Note {nid}')
            break
    if _text(note, 'InstrumentArticulation'):
        src['articulation'] = int(_text(note, 'InstrumentArticulation'))
    if 'Element' in props and 'midi' not in src:
        element = int(_text(props['Element'], 'Element', '-1'))
        variation = int(_text(props.get('Variation'), 'Variation', '0'))
        if 0 <= element < len(_GP6_KIT):
            src['midi'] = _GP6_VARIANTS.get((element, variation), _GP6_KIT[element])
    for tag, key in (('ConcertPitch', 'concert'), ('TransposedPitch', 'transposed')):
        if tag not in props:
            continue
        p = props[tag].find('Pitch')
        step, octave = _text(p, 'Step'), _text(p, 'Octave')
        # C/-1 is GP's "no spelled pitch" sentinel for percussion.
        if step in ('C', 'D', 'E', 'F', 'G', 'A', 'B') and octave and octave != '-1':
            alter = {'#': 1, 'b': -1, 'x': 2, '##': 2, 'bb': -2}.get(_text(p, 'Accidental'), 0)
            src[key] = 12 * int(octave) + 'C D EF G A B'.index(step) + alter

    for tag, flag in (('Muted', 'dead'), ('PalmMuted', 'palmMute'), ('HopoOrigin', 'hammer'),
                      ('HopoDestination', 'hopoDestination'), ('Tapped', 'tapping'),
                      ('LetRing', 'letRing'), ('Vibrato', 'vibrato'), ('Staccato', 'staccato'),
                      ('AccentuatedNote', 'accent'), ('HeavyAccentuatedNote', 'heavyAccent'),
                      ('GhostNote', 'ghost')):
        if _enabled(props.get(tag)) or _enabled(note.find(tag)):
            fx[flag] = True
    if _text(note, 'AntiAccent').lower() in ('normal', 'ghost'):
        fx['ghost'] = True
    accent = int(_text(note, 'Accent', '0'))
    for bit, flag in ((1, 'staccato'), (4, 'accent'), (8, 'heavyAccent')):
        if accent & bit:
            fx[flag] = True
    if 'Slide' in props:
        flags = int(_text(props['Slide'], 'Flags', '2'))
        slides = [name for i, name in enumerate(_SLIDES) if flags & (1 << i)]
        if slides:
            fx['slide'] = slides[0]
        if len(slides) != 1 or flags & ~63:
            fx['slideFlags'] = flags
            fx['slides'] = slides
    if 'HarmonicType' in props or _enabled(props.get('Harmonic')) or _enabled(note.find('Harmonic')):
        p = props.get('HarmonicType')
        kind = _text(p, 'HType') or _text(p, 'Type') or _text(note, 'Harmonic')
        fx['harmonic'] = {'tapped': 'tap', 'tap': 'tap', 'pinch': 'pinch',
                          'artificial': 'artificial', 'semi': 'semi'}.get(kind.lower(), 'natural')
        if 'HarmonicFret' in props:
            fx['harmonicFret'] = float(_text(props['HarmonicFret'], 'HFret', '12'))
    if _enabled(props.get('Bended')) or any(k in props for k in (
            'BendDestinationValue', 'BendMiddleValue', 'BendOriginValue')):
        fx['bend'] = _bend(props)
    if _text(note, 'Trill'):
        fx['trill'] = True
        fx['trillMidi'] = int(_text(note, 'Trill'))
    tie = note.find('Tie')
    if tie is not None:
        if tie.get('origin') in ('true', '1'):
            fx['tieOrigin'] = True
        if tie.get('destination') in ('true', '1'):
            fx['tieDestination'] = True
    src['type'] = ('tie' if fx.get('tieDestination') else 'dead' if fx.get('dead')
                   else 'ghost' if fx.get('ghost') else 'normal')
    return src


def _beat_template(beat, rhythms, notes):
    rhythm = beat.find('Rhythm')
    duration = rhythms[rhythm.get('ref')] if rhythm is not None else {'value': 4, 'dotted': False}
    refs = [(nid, notes[nid]) for nid in _text(beat, 'Notes').split() if nid != '-1']
    velocity = _DYNAMICS.get(_text(beat, 'Dynamic').upper(), 96)
    extra = {}
    for tag, key in (('Chord', 'chord'), ('FreeText', 'text'), ('GraceNotes', 'graceNotes')):
        if _text(beat, tag):
            extra[key] = _text(beat, tag)
    lyrics = [(line.text or '').strip() or _text(line, 'Text') for line in beat.findall('Lyrics/Line')]
    if any(lyrics):
        extra['lyrics'] = next(s for s in lyrics if s)
        if len(lyrics) > 1:
            extra['lyricLines'] = lyrics
    props = {p.get('name'): p for p in beat.findall('Properties/Property')}
    fx = {}
    for tag, key in (('Slapped', 'slap'), ('Popped', 'pop'), ('Tapped', 'tapping'),
                     ('Vibrato', 'vibrato'), ('VibratoWTremBar', 'vibrato')):
        if _enabled(props.get(tag)) or _enabled(beat.find(tag)):
            fx[key] = True
    if 'VibratoWTremBar' in props:
        fx['vibratoWTremBar'] = _text(props['VibratoWTremBar'], 'Strength', 'Slight')
    if any(src['effect'].get('tapping') for _, src in refs):
        fx['tapping'] = True
    if 'Brush' in props:
        fx['stroke'] = _text(props['Brush'], 'Direction').lower()
    if fx:
        extra['effect'] = fx
    return duration, refs, velocity, extra


def _automations(parent):
    result = []
    if parent is not None:
        for a in parent.findall('Automations/Automation'):
            position = float(_text(a, 'Position', '0'))
            if not math.isfinite(position):
                raise ValueError('Invalid GPIF automation position')
            result.append({'type': _text(a, 'Type'), 'bar': int(_text(a, 'Bar', '0')),
                           'position': position,
                           'linear': _text(a, 'Linear') == 'true', 'value': _text(a, 'Value')})
    return result


def _mixer(track):
    strip = track.find('RSE/ChannelStrip')
    params = _text(strip, 'Parameters').split()
    # GP7/8 ChannelStrip DSP parameters 11 and 12 are normalized pan and level.
    controls = {'DSPParam_11': float(params[11]) if len(params) > 11 else 0.5,
                'DSPParam_12': float(params[12]) if len(params) > 12 else 100 / 127}
    bypassed = _text(strip, 'ByPassedAutomations').split()
    automations = _automations(strip)
    for change in automations:
        key = change['type']
        if (key in controls and key not in bypassed and change['bar'] == 0
                and change['position'] == 0):
            controls[key] = float(change['value'])
    result = {}
    for key, name in (('DSPParam_11', 'Pan'), ('DSPParam_12', 'Volume')):
        raw = _text(track, 'GeneralMidi/' + name) or _text(track, name)
        scaled = float(raw) if raw else controls[key] * 127
        result[name.lower()] = max(0, min(127, round(scaled)))
    if automations:
        result['mixerAutomations'] = automations
    if bypassed:
        result['bypassedAutomations'] = bypassed
    return result


def _staff(staff, ti):
    tuning = _text(staff, './/Property[@name="Tuning"]/Pitches').split()
    capo = int(_text(staff, './/Property[@name="CapoFret"]/Fret', '0'))
    if not 0 <= capo <= 127:
        raise ValueError(f'Track {ti+1}: invalid capo')
    return {'tuning': [_pitch(x, f'Track {ti+1} tuning') for x in reversed(tuning)],
            'capo': capo, 'fretCount': int(_text(staff, './/Property[@name="FretCount"]/Number', '24'))}


def _track(el, ti):
    name = _text(el, 'Name', f'Track {ti+1}')
    kind = _text(el, 'InstrumentSet/Type')
    # In GP6 a stringed instrument may use a vocal/keyboard MIDI patch.
    # Its notes still use string/fret coordinates and require the tuning.
    instrument = el.find('Instrument')
    if not kind and instrument is not None:
        ref = instrument.get('ref', '').lower()
        if re.search(r'(^|-)gtr\d*$', ref):
            kind = 'guitar'
        elif re.search(r'(^|-)bass\d*$', ref):
            kind = 'bass'
        elif ref == 'drmkt':
            kind = 'drumKit'
    staff_els = el.findall('Staves/Staff') or [el]
    staves = [_staff(staff, ti) for staff in staff_els]
    # Some older GPIF variants use a shared, track-level tuning.
    if el.find('Properties') is not None:
        shared = _staff(el.find('Properties'), ti)
        staves = [s if s['tuning'] else shared.copy() for s in staves]
    first = staves[0]
    tuning = first['tuning']
    arts = {}
    for i, art in enumerate(el.findall('.//Articulation')):
        output = _text(art, 'OutputMidiNumber')
        if output.isdigit() and int(output) <= 127:
            arts[int(art.get('id', i))] = int(output)
    channel = (_text(el, 'MidiConnection/PrimaryChannel') or _text(el, 'GeneralMidi/PrimaryChannel')
               or _text(el, 'PrimaryChannel'))
    gm = el.find('GeneralMidi')
    drums = (kind.lower() in ('drumkit', 'drums', 'percussion') or channel == '9'
             or gm is not None and gm.get('table') == 'Percussion'
             or bool(re.search(r'drum|percussion|架子鼓', name, re.I))
             or not kind and bool(arts) and not any(tuning))
    program = _text(el, 'Sounds/Sound/MIDI/Program') or _text(el, 'GeneralMidi/Program')
    # GP writes a dummy six-string guitar tuning even on violin and keyboard
    # staves. Keep the source staff metadata but suppress impossible TAB.
    if kind:
        fretted = bool(re.search(r'guitar|^bass$|electricbass|acousticbass|banjo|ukulele|mandolin|lute|sitar|bouzouki|oud',
                                 kind, re.I))
    elif program:
        fretted = 24 <= int(program) <= 39 or int(program) in (104, 105)
    else:
        fretted = not re.search(r'vocal|piano|synth|keyboard|violin|cello|钢琴|键盘|人声', name, re.I)
    mixed = any((s['tuning'], s['capo']) != (tuning, first['capo']) for s in staves[1:])
    if drums or not any(tuning) or not fretted or mixed:
        tuning = []
    clef = default_clef_for_tuning(tuning, drums)
    color = _text(el, 'Color').split()
    tr = {
        'id': new_id('tr'), 'name': name, 'instrumentSet': kind, 'staves': staves,
        'instrument': int(program or (0 if not tuning else 33 if clef == 'bass' else 25)),
        'channel': int(channel) % 16 if channel else (9 if drums else (ti if ti < 9 else ti + 1) % 16),
        'isPercussion': drums, 'clef': clef, 'tuning': tuning,
        'fretCount': first['fretCount'] if tuning else 0, 'capo': first['capo'] if tuning else 0,
        'color': ('#%02x%02x%02x' % tuple(int(c) for c in color[:3])
                  if len(color) >= 3 else TRACK_COLORS[ti % len(TRACK_COLORS)]),
        'muted': _text(el, 'PlaybackState') == 'Mute', 'solo': _text(el, 'PlaybackState') == 'Solo',
        'measures': [], **_mixer(el)
    }
    if mixed and fretted and not drums:
        tr['independentTunings'] = True
    changes = _automations(el)
    if changes:
        tr['automations'] = changes
    lyrics = [{'text': _text(line, 'Text'), 'offset': int(_text(line, 'Offset', '0'))}
              for line in el.findall('Lyrics/Line') if _text(line, 'Text')]
    if lyrics:
        tr['lyrics'] = lyrics
    transposition = int(_text(el, 'Transpose/Octave', '0')) * 12 + int(_text(el, 'Transpose/Chromatic', '0'))
    if transposition:
        tr['transpose'] = transposition
    shared = {node.get('id'): node.get('name') for node in el.findall('Properties//Item[@name]')}
    chords = [{**shared, **{n.get('id'): n.get('name') for n in staff.findall('.//Item[@name]')}}
              for staff in staff_els]
    return tr, arts, chords


def _headers(master_bars, master_track):
    changes = defaultdict(list)
    for auto in _automations(master_track):
        if auto['type'] != 'Tempo':
            continue
        idx = auto['bar']
        try:
            value = float(auto['value'].split()[0])
        except (ValueError, IndexError) as exc:
            raise ValueError(f'Bar {idx+1}: invalid GPIF tempo automation') from exc
        position = auto['position']
        if not 1 <= value <= 1000 or not 0 <= position <= 1:
            raise ValueError(f'Bar {idx+1}: invalid GPIF tempo or position')
        changes[idx].append({'position': position, 'bpm': round(value), 'linear': auto['linear']})

    headers = []
    ts, acc, mode = '4/4', 0, 'major'
    for mi, mb in enumerate(master_bars):
        ts = _text(mb, 'Time', ts)
        try:
            top, bottom = ts.split('/')
            groups = [int(x) for x in top.split('+')]
            num, den = sum(groups), int(bottom)
        except ValueError as exc:
            raise ValueError(f'Bar {mi+1}: invalid GPIF meter {ts!r}') from exc
        if min(groups) < 1 or num > 64 or den not in (1, 2, 4, 8, 16, 32, 64):
            raise ValueError(f'Bar {mi+1}: invalid GPIF meter {ts!r}')
        acc = int(_text(mb, 'Key/AccidentalCount', str(acc)))
        mode = _text(mb, 'Key/Mode', mode).lower()
        header = {'number': mi + 1, 'timeSignature': {'num': num, 'den': den},
                  'keySignature': FIFTHS_TO_KEY.get(acc, 'CMajor'), 'keyMode': mode}
        text, letter = _text(mb, 'Section/Text'), _text(mb, 'Section/Letter')
        if text or letter:
            header['marker'] = {'title': text or letter, 'color': '#38bdf8'}
            if letter:
                header['marker']['letter'] = letter
        if mi in changes:
            header['tempoChanges'] = sorted(changes[mi], key=lambda c: c['position'])
            for c in changes[mi]:
                if c['position'] == 0:
                    header['tempo'] = c['bpm']
        endings = {int(n) for n in re.findall(r'\d+', _text(mb, 'AlternateEndings'))}
        if endings:
            header['repeatAlternative'] = sum(1 << (n - 1) for n in endings if 1 <= n <= 8)
        repeat = mb.find('Repeat')
        if repeat is not None:
            if repeat.get('start') in ('true', '1'):
                header['repeatOpen'] = True
            if repeat.get('end') in ('true', '1'):
                header['repeatClose'] = max(2, int(repeat.get('count', '2') or 2))
        headers.append(header)
    return headers


def _resolve_note(src, track, staff, voice, previous, articulations, velocity, index, nid):
    """Resolve the reusable template in the current instrument and voice."""
    fx = src['effect']
    midi = src.get('midi')
    fret = src.get('fret')
    tuning = track['tuning']
    source = track['staves'][staff] if track.get('independentTunings') else track
    source_tuning = source['tuning']
    if source_tuning and 'string' in src:
        if fret is not None and fret < 0:
            raise ValueError(f'Note {nid}: invalid fret')
        string = len(source_tuning) - src['string']
        if not 1 <= string <= len(source_tuning):
            raise ValueError(f'Note {nid}: string is outside tuning')
        if fret is not None:
            midi = source_tuning[string - 1] + fret + source['capo']
    else:
        string = index + 1
    prior = previous.get(string)
    if track['isPercussion']:
        # Real drum tracks have C/-1 in *both* pitch fields. Some kits use a
        # valid direct MIDI hit even when the articulation index is -1.
        if midi is None:
            articulation = src.get('articulation')
            midi = fret or articulations.get(articulation, articulation if articulation is not None else fret)
    elif midi is None:
        midi = src.get('concert')
        if midi is None and 'transposed' in src:
            midi = src['transposed'] + track.get('transpose', 0)
        if midi is None and not tuning:
            midi = fret
    if src['type'] == 'tie' and prior and (midi is None or tuning and fret is None):
        fret, midi = prior['fret'], prior['midi']
    if midi is None or not 0 <= midi <= 127:
        raise ValueError(f'Note {nid}: pitch {midi} must be in MIDI range 0–127')
    if not tuning:
        fret = midi
    elif string > len(tuning):
        raise ValueError(f'Note {nid}: chord has more notes than strings')
    elif fret is None:
        fret = midi - tuning[string - 1] - track['capo']
    if fx.get('hopoDestination') and prior:
        prior.setdefault('effect', {})['hammer'] = True
    note = {'string': string, 'fret': fret, 'midi': midi, 'velocity': velocity, 'type': src['type']}
    if fx:
        note['effect'] = fx.copy()
    if track['isPercussion'] and 'articulation' in src:
        note['articulation'] = src['articulation']
    if track.get('independentTunings') and 'fret' in src:
        note['sourceFret'] = src['fret']
    if staff or voice or len(track['staves']) > 1:
        note.update(staff=staff, voice=voice)
    previous[string] = note
    return note


def _dispatch_lyrics(track):
    if not track.get('lyrics'):
        return
    # GP7/8 normally dispatches lyrics directly onto beats. Some producers
    # leave only the original track text and a zero-based measure offset.
    if any(b.get('lyrics') for m in track['measures'] for b in m['beats']):
        return
    for i, line in enumerate(track['lyrics']):
        beats = (b for m in track['measures'][max(0, line['offset']):] for b in m['beats']
                 if b['notes'] and not b.get('graceNotes') and any(n['type'] != 'tie' for n in b['notes']))
        for b, word in zip(beats, line['text'].split()):
            if word != '-':
                value = word.replace('+', ' ')
                b.setdefault('lyrics', value)
                if len(track['lyrics']) > 1:
                    b.setdefault('lyricLines', [''] * len(track['lyrics']))[i] = value


def _separate_fretted_voices(track):
    """Keep the primary TAB positions when merging voices on the same string.

    Only move a conflicting note to a free string at exactly the same pitch.
    Preserve its source fingering and carry the change through its tied beats.
    """
    tuning = [pitch + track['capo'] for pitch in track['tuning']]
    moved = {}
    for measure in track['measures']:
        for beat in measure['beats']:
            notes = beat['notes']
            if not moved and len({n['string'] for n in notes}) == len(notes):
                continue
            keys = [(n.get('staff', 0), n.get('voice', 0), n['string']) for n in notes]
            if len(set(keys)) != len(notes):
                continue  # A duplicate inside one voice is not a merge conflict.
            locked = {}
            used = set()
            # Reserve sounding strings first, then preserve each free string.
            for i in sorted(range(len(notes)), key=lambda j: (notes[j]['type'] != 'tie', keys[j])):
                n, key = notes[i], keys[i]
                if n['type'] != 'tie':
                    moved.pop(key, None)
                string = moved.get(key, n['string'])
                if string not in used:
                    locked[i] = (string, n['midi'] - tuning[string - 1])
                    used.add(string)
            pitches = [n['midi'] for n in notes]
            positions = auto_fingering_sequence([pitches], tuning, track['fretCount'], fixed=[locked])[0]
            if len({s for s, _ in positions}) < len(notes) or any(
                    tuning[s - 1] + f != p or f < 0 for (s, f), p in zip(positions, pitches)):
                continue  # Leave impossible chords for the exporter's validation.
            for n, key, (string, fret) in zip(notes, keys, positions):
                if string != n['string']:
                    moved[key] = string
                    n.update(sourceString=n['string'], sourceFret=n['fret'], string=string, fret=fret)


_INVALID_XML_CHARS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def _parse_gpif_stream(score_file):
    data = score_file.read()
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        # Some GP8 exports contain corrupted multibyte filenames inside
        # <EmbeddedFilePath> (e.g. non-UTF-8 bytes after a truncated kanji).
        text = data.decode('utf-8', errors='replace')
        text = _INVALID_XML_CHARS.sub('', text)
        return ET.fromstring(text.encode('utf-8'))


def _extract_sync_points(master_track, bar_count=None):
    if master_track is None:
        return []
    points = []
    for a in master_track.findall('Automations/Automation'):
        if _text(a, 'Type') != 'SyncPoint':
            continue
        val = a.find('Value')
        if val is None:
            continue
        try:
            bar = int(_text(a, 'Bar', _text(val, 'BarIndex', '0')))
            position = float(_text(a, 'Position', '0'))
            bar_occ = int(_text(val, 'BarOccurrence', '0'))
            frame_offset = int(round(float(_text(val, 'FrameOffset', '0'))))
            mod_tempo = float(_text(val, 'ModifiedTempo', '0'))
            orig_raw = _text(val, 'OriginalTempo', '')
            orig_tempo = float(orig_raw) if orig_raw else None
        except (ValueError, TypeError):
            continue
        if (bar < 0 or (bar_count is not None and bar >= bar_count)
                or not math.isfinite(position) or not 0 <= position <= 1
                or not math.isfinite(mod_tempo) or not 1 <= mod_tempo <= 1000):
            continue
        item = {
            'bar': bar,
            'position': position,
            'frameOffset': frame_offset,
            'modifiedTempo': round(mod_tempo, 6),
        }
        if orig_tempo is not None and math.isfinite(orig_tempo) and orig_tempo > 0:
            item['originalTempo'] = round(orig_tempo, 6)
        if bar_occ:
            item['barOccurrence'] = bar_occ
        points.append(item)
    points.sort(key=lambda p: (p['bar'], p['position'], p.get('barOccurrence', 0)))
    return points


def _find_asset_entry(archive, embedded_path, sha1_hint=''):
    files = [i for i in archive.infolist()
             if not i.is_dir() and i.filename.startswith('Content/Assets/')]
    if not files:
        return None
    if embedded_path:
        norm = embedded_path.replace('\\', '/')
        for info in files:
            if info.filename == norm:
                return info
        low = norm.lower()
        for info in files:
            if info.filename.lower() == low:
                return info
        base = os.path.basename(norm)
        stem = base.split('.', 1)[0].strip()
        if len(stem) >= 8:
            for info in files:
                if stem.lower() in os.path.basename(info.filename).lower():
                    return info
    if sha1_hint and len(sha1_hint) >= 8:
        hint = sha1_hint.lower()
        for info in files:
            if hint[:12] in os.path.basename(info.filename).lower():
                return info
    if len(files) == 1:
        return files[0]
    return None


def _extract_backing_track(root, archive=None, audio_sink=None):
    bt = root.find('BackingTrack')
    if bt is None:
        return None
    assets = {}
    for el in root.findall('Assets/Asset'):
        aid = el.get('id', '')
        assets[aid] = {
            'originalPath': _text(el, 'OriginalFilePath'),
            'embeddedPath': _text(el, 'EmbeddedFilePath'),
            'sha1': _text(el, 'OriginalFileSha1'),
        }
    asset_id = _text(bt, 'AssetId', '')
    asset = assets.get(asset_id) or (next(iter(assets.values())) if len(assets) == 1 else None)
    original_path = (asset or {}).get('originalPath', '')
    embedded_path = (asset or {}).get('embeddedPath', '')
    sha1_hint = (asset or {}).get('sha1', '')
    original_name = os.path.basename(original_path.replace('\\', '/')) if original_path else ''
    name = _text(bt, 'Name', 'Audio Track')
    state = _text(bt, 'PlaybackState', 'Default')
    enabled = _text(bt, 'Enabled', 'true').lower() not in ('false', '0', 'off')
    params = _text(bt, 'ChannelStrip/Parameters').split()
    try:
        pan = max(0, min(127, round(float(params[11]) * 127))) if len(params) > 11 else 64
    except ValueError:
        pan = 64
    try:
        volume = max(0, min(127, round(float(params[12]) * 127))) if len(params) > 12 else 100
    except ValueError:
        volume = 100
    try:
        frame_padding = int(round(float(_text(bt, 'FramePadding', '0') or '0')))
    except ValueError:
        frame_padding = 0
    try:
        semitones = int(round(float(_text(bt, 'Semitones', '0') or '0')))
    except ValueError:
        semitones = 0
    try:
        cents = int(round(float(_text(bt, 'Cents', '0') or '0')))
    except ValueError:
        cents = 0

    bar_count = len(root.findall('MasterBars/MasterBar')) or None
    sync_points = _extract_sync_points(root.find('MasterTrack'), bar_count=bar_count)
    info = {
        'id': '',
        'name': original_name if name in ('', 'Audio Track') and original_name else name,
        'originalName': original_name or name,
        'mimeType': 'application/octet-stream',
        'enabled': enabled,
        'muted': state == 'Mute',
        'solo': state == 'Solo',
        'volume': volume,
        'pan': pan,
        'framePadding': frame_padding,
        'sampleRate': 44100,
        'semitones': semitones,
        'cents': cents,
        'syncPoints': sync_points,
        'useSyncPoints': bool(sync_points),
        'hasAudio': False,
        'missing': True,
        'source': 'missing',
    }
    entry = _find_asset_entry(archive, embedded_path, sha1_hint) if archive is not None else None
    if entry is not None:
        display_name = original_name or os.path.basename(entry.filename)
        if audio_sink is not None:
            with archive.open(entry) as audio_file:
                stored = audio_sink(audio_file, filename=display_name, sha1_hint=sha1_hint)
            info.update({
                'id': stored['id'],
                'audioUrl': stored['audioUrl'],
                'mimeType': stored['mimeType'],
                'size': stored['size'],
                'hasAudio': True,
                'missing': False,
                'source': 'embedded',
            })
        else:
            with archive.open(entry) as audio_file:
                head = audio_file.read(32)
            mime, _ = detect_audio_mime(head, display_name)
            info.update({
                'mimeType': mime,
                'size': entry.file_size,
                'hasAudio': True,
                'missing': False,
                'source': 'embedded',
            })
    return info


def read_gp7_zip(path_or_bytes, filename='', audio_sink=None):
    """Open score XML and optionally stream embedded GP7/8 BackingTrack audio."""
    raw = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else path_or_bytes
    with zipfile.ZipFile(raw) as archive:
        try:
            entry = archive.getinfo(_SCORE_ENTRY)
        except KeyError as exc:
            raise ValueError('Not a valid Guitar Pro 7/8 (.gp) archive: missing Content/score.gpif') from exc
        if entry.file_size > 64 * 1024 * 1024:
            raise ValueError('GPIF XML exceeds 64 MiB')
        with archive.open(entry) as score_file:
            root = _parse_gpif_stream(score_file)
        if root.tag.startswith('{'):
            for element in root.iter():
                element.tag = element.tag.rsplit('}', 1)[-1]
        backing = _extract_backing_track(root, archive=archive, audio_sink=audio_sink)
    return read_gpif(root, filename, backing_track=backing)


def read_gpif(root, filename='', backing_track=None):
    """Resolve a GPIF document shared by GP6 BCFS and GP7/8 ZIP archives."""
    if root.tag.startswith('{'):
        for element in root.iter():
            element.tag = element.tag.rsplit('}', 1)[-1]

    master_bars = root.findall('MasterBars/MasterBar')
    track_els = root.findall('Tracks/Track')
    if not master_bars or not track_els:
        raise ValueError('GPIF has no master bars or tracks')
    headers = _headers(master_bars, root.find('MasterTrack'))
    order = _text(root, 'MasterTrack/Tracks').split()
    if order:
        rank = {tid: i for i, tid in enumerate(order)}
        track_els.sort(key=lambda el: rank.get(el.get('id'), len(order)))

    rhythms = {r.get('id'): _rhythm(r) for r in root.findall('Rhythms/Rhythm')}
    notes = {n.get('id'): _note_template(n) for n in root.findall('Notes/Note')}
    beats = {b.get('id'): _beat_template(b, rhythms, notes) for b in root.findall('Beats/Beat')}
    voices = {v.get('id'): [beats[bid] for bid in _text(v, 'Beats').split() if bid != '-1']
              for v in root.findall('Voices/Voice')}
    bars = {b.get('id'): (_text(b, 'Clef'), _text(b, 'Voices').split()) for b in root.findall('Bars/Bar')}
    rows = [_text(mb, 'Bars').split() for mb in master_bars]

    tracks = []
    beat_ids = count()
    start = 0
    for ti, el in enumerate(track_els):
        track, arts, chords = _track(el, ti)
        staff_count = len(track['staves'])
        previous = defaultdict(dict)
        for mi, row in enumerate(rows):
            lanes = []
            for si, bar_id in enumerate(row[start:start + staff_count]):
                if bar_id == '-1':
                    continue
                clef, vids = bars[bar_id]
                if clef:
                    track['staves'][si].setdefault('clef', clef)
                    if not mi and not si and not track['tuning'] and not track['isPercussion']:
                        track['clef'] = {'F4': 'bass', 'C3': 'alto', 'C4': 'tenor'}.get(clef, 'treble')
                for vi, vid in enumerate(vids):
                    if vid == '-1':
                        continue
                    lane = []
                    prior = previous[si, vi]
                    for dur, refs, velocity, extra in voices[vid]:
                        hits = [_resolve_note(n, track, si, vi, prior, arts, velocity, i, nid)
                                for i, (nid, n) in enumerate(refs)]
                        # Beat IDs need only be unique within a score. Avoid generating
                        # and transferring a UUID for every occurrence of every rest.
                        beat = {'id': f'b{next(beat_ids)}', 'duration': dur.copy(),
                                'isRest': not hits, 'notes': hits, **extra}
                        if 'chord' in extra:
                            beat['chord'] = chords[si].get(extra['chord'], extra['chord'])
                        lane.append(beat)
                    lanes.append(lane)
            merged = combine_voices(lanes, headers[mi]['timeSignature'], fretted=bool(track['tuning']))
            track['measures'].append({'number': mi + 1, 'beats': merged})
        start += staff_count
        tuning = track['tuning']
        if tuning and any(n['fret'] < 0 or tuning[n['string'] - 1] + n['fret'] + track['capo'] != n['midi']
                          for m in track['measures'] for b in m['beats'] for n in b['notes']):
            track = refinger_track(track)
        elif tuning:
            _separate_fretted_voices(track)
        _dispatch_lyrics(track)
        tracks.append(track)

    score = root.find('Score')
    first = headers[0]
    title = os.path.splitext(os.path.basename(filename or 'Untitled'))[0]
    score_dict = {
        'id': new_id('score'),
        'meta': {
            'title': _text(score, 'Title', title), 'subtitle': _text(score, 'SubTitle'),
            'artist': _text(score, 'Artist'), 'album': _text(score, 'Album'),
            'tab': _text(score, 'Tabber'), 'copyright': _text(score, 'Copyright'),
            'instructions': _text(score, 'Instructions'), 'comments': _text(score, 'Notices'),
            'tempo': first.get('tempo', 120), 'keySignature': first['keySignature'],
            'keyMode': first['keyMode'], 'timeSignature': first['timeSignature'], 'encoding': 'gbk',
        },
        'measures': headers,
        'tracks': tracks,
    }
    if backing_track is not None:
        score_dict['backingTrack'] = backing_track
    return score_dict
