# -*- coding: utf-8 -*-
"""Read & write Guitar Pro files (GP3–5 read/write, GP6–8 read), MIDI & MusicXML.

Uses PyGuitarPro for .gp3/.gp4/.gp5 binary I/O with smart encoding detection
(GBK / Shift-JIS / CP1252 / UTF-8 fallback), a shared GPIF parser for GP6
BCFZ/BCFS and GP7/8 ZIP, a music21 MIDI byte reader, and native MusicXML / SMF writers.
"""
import io
import codecs
import math
import os
import re
import struct
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from fractions import Fraction

import guitarpro as gp
from guitarpro.gp3 import GP3File

from .gpif import read_gp7_zip as _read_gp7_zip, read_gpif as _read_gpif
from .score_model import (
    KEY_SIGNATURES, FIFTHS_TO_KEY, default_clef_for_tuning,
    default_tuning_for_strings, new_id,
    duration_to_quarters, meter_quarters,
    split_duration, rest_beats, refinger_track, combine_voices, TRACK_COLORS,
)

ENCODINGS_TRY = ('utf-8', 'gbk', 'gb18030', 'cp1252', 'shift_jis', 'latin-1')


def _gp_encoding(value):
    """Allow common encoding aliases while excluding non-text codecs."""
    if not isinstance(value, str):
        raise ValueError('GP encoding must be a code page name')
    try:
        name = codecs.lookup(value).name
    except LookupError as exc:
        raise ValueError(f'Unsupported GP encoding: {value}') from exc
    if name == 'iso8859-1':
        name = 'latin-1'
    if name not in ENCODINGS_TRY and name != 'cp932':
        raise ValueError(f'Unsupported GP encoding: {value}')
    return name


def _safe_encode_text(text, encoding, limit=255):
    """Avoid leaving half of a multibyte character in a fixed-size GP field."""
    if not text:
        return ''
    return str(text).encode(encoding)[:limit].decode(encoding, errors='ignore')


def _detect_encoding_for_score(score):
    parts = [
        score.get('meta', {}).get('title', ''),
        score.get('meta', {}).get('subtitle', ''),
        score.get('meta', {}).get('artist', ''),
        score.get('meta', {}).get('tab', ''),
    ]
    for tr in score.get('tracks', []):
        parts.append(tr.get('name', ''))
    for mh in score.get('measures', []):
        if mh.get('marker', {}).get('title'):
            parts.append(mh['marker']['title'])
    joined = ''.join(parts)
    if all(ord(c) < 128 for c in joined):
        return 'cp1252'
    if any(0x3040 <= ord(c) <= 0x30FF for c in joined):
        return 'shift_jis'
    return 'gbk'


def _parse_gp_with_encoding(path_or_bytes, encoding=None):
    encs = [_gp_encoding(encoding)] if encoding else ENCODINGS_TRY
    if hasattr(path_or_bytes, 'read'):
        path_or_bytes = path_or_bytes.read()
    last_err = None
    for enc in encs:
        try:
            if isinstance(path_or_bytes, (bytes, bytearray)):
                return gp.parse(io.BytesIO(path_or_bytes), encoding=enc), enc
            return gp.parse(path_or_bytes, encoding=enc), enc
        except Exception as exc:
            last_err = exc
            if not isinstance(exc, UnicodeDecodeError) and not isinstance(exc.__cause__, UnicodeDecodeError):
                break
    raise ValueError(f'Invalid Guitar Pro file: {last_err}') from last_err


class _KeyAwareGP3Writer(GP3File):
    """Write GP3's documented key-change flag, omitted by PyGuitarPro's writer."""
    def writeMeasureHeader(self, header, previous=None):
        flags = self.packMeasureHeaderFlags(header, previous)
        if not previous or previous.keySignature != header.keySignature:
            flags |= 0x40
        self.writeMeasureHeaderValues(header, flags)
        if flags & 0x40:
            for value in header.keySignature.value:
                self.writeI8(value)

    def packNoteFlags(self, note):
        flags = super().packNoteFlags(note)
        return flags | 0x40 if note.effect.accentuatedNote else flags


def _to_gp_color(value, default=None):
    if isinstance(value, str) and len(value) == 7 and value.startswith('#'):
        try:
            return gp.Color(*(int(value[i:i + 2], 16) for i in (1, 3, 5)))
        except ValueError:
            pass
    return default or gp.Color(255, 0, 0)


def _key_enum_to_name(key_enum):
    if key_enum is None:
        return 'CMajor'
    name = getattr(key_enum, 'name', None)
    if name in KEY_SIGNATURES:
        return name
    val = getattr(key_enum, 'value', None)
    if isinstance(val, tuple) and len(val) == 2:
        return FIFTHS_TO_KEY.get(val[0], 'CMajor')
    return 'CMajor'


def _gp_key(name, mode):
    return gp.KeySignature((KEY_SIGNATURES.get(name, KEY_SIGNATURES['CMajor'])['fifths'],
                            int(mode == 'minor')))


def _slide_to_str(slides):
    if not slides:
        return None
    for sl in slides:
        n = getattr(sl, 'name', '')
        if n == 'shiftSlideTo':
            return 'shift'
        if n == 'legatoSlideTo':
            return 'legato'
        if n == 'intoFromBelow':
            return 'inBelow'
        if n == 'intoFromAbove':
            return 'inAbove'
        if n == 'outDownwards':
            return 'outDown'
        if n == 'outUpwards':
            return 'outUp'
    return None


def _harmonic_to_str(h):
    if not h:
        return None
    n = getattr(h, 'name', '') or type(h).__name__.lower()
    if 'natural' in n.lower():
        return 'natural'
    if 'artificial' in n.lower():
        return 'artificial'
    if 'pinch' in n.lower():
        return 'pinch'
    if 'tap' in n.lower():
        return 'tap'
    return 'natural'


def _note_type_to_str(nt):
    if nt == gp.NoteType.tie:
        return 'tie'
    if nt == gp.NoteType.dead:
        return 'dead'
    return 'normal'


_GPX_LIMIT = 64 * 1024 * 1024
_BCFS_SECTOR = 4096


def _decompress_bcfz(data):
    """Decode a GP6 BCFZ bitstream, including the nested BCFS signature."""
    if len(data) < 8 or data[:4] != b'BCFZ':
        raise ValueError('Invalid BCFZ header')
    size, = struct.unpack_from('<I', data, 4)
    if not 4 <= size <= _GPX_LIMIT:
        raise ValueError('Invalid BCFZ size (maximum 64 MiB)')
    pos = 64

    def read_bits(count, little=False):
        # Bytes are consumed MSB first. Only distances, match lengths and
        # literal counts encode their least significant bit first.
        nonlocal pos
        if pos + count > len(data) * 8:
            raise ValueError('Truncated BCFZ bitstream')
        value = 0
        for i in range(count):
            bit = (data[pos // 8] >> (7 - pos % 8)) & 1
            value |= bit << (i if little else count - 1 - i)
            pos += 1
        return value

    out = bytearray()
    while len(out) < size:
        if read_bits(1):
            width = read_bits(4)
            distance = read_bits(width, little=True)
            length = read_bits(width, little=True)
            if not 0 < distance <= len(out) or not 0 < length <= distance:
                raise ValueError('Invalid BCFZ back-reference')
            start = len(out) - distance
            out.extend(out[start:start + length])
        else:
            count = read_bits(2, little=True)
            if not count:
                raise ValueError('Empty BCFZ literal run')
            for _ in range(count):
                out.append(read_bits(8))
    if len(out) != size:
        raise ValueError('BCFZ output exceeds declared size')
    return out


def _gpx_score_xml(data):
    """Read only score.gpif via its BCFS file entry and ordered sector list."""
    if data[:4] == b'BCFZ':
        data = _decompress_bcfz(data)
    if data[:4] != b'BCFS' or len(data) > _GPX_LIMIT:
        raise ValueError('Invalid or oversized GP6 BCFS archive')
    fs = memoryview(data)[4:]
    if len(fs) % _BCFS_SECTOR:
        raise ValueError('Truncated BCFS sector')
    sectors = len(fs) // _BCFS_SECTOR
    for sector in range(1, sectors):
        offset = sector * _BCFS_SECTOR
        if struct.unpack_from('<I', fs, offset)[0] != 2:  # regular file
            continue
        name = bytes(fs[offset + 4:offset + 131]).split(b'\0', 1)[0]
        if name.lower() != b'score.gpif':
            continue
        size, = struct.unpack_from('<I', fs, offset + 140)
        count = (size + _BCFS_SECTOR - 1) // _BCFS_SECTOR
        if not count or 148 + 4 * count > _BCFS_SECTOR or count >= sectors:
            raise ValueError('Invalid BCFS score.gpif size')
        blocks = struct.unpack_from(f'<{count}I', fs, offset + 148)
        if (min(blocks) < 1 or max(blocks) >= sectors or sector in blocks
                or len(set(blocks)) != count):
            raise ValueError('Invalid BCFS score.gpif sector list')
        return b''.join(fs[b * _BCFS_SECTOR:(b + 1) * _BCFS_SECTOR] for b in blocks)[:size]
    raise ValueError('GP6 BCFS archive missing score.gpif')


def read_gtp(path_or_bytes, filename='', encoding=None, audio_sink=None):
    """Read a .gp3, .gp4, .gp5, .gpx (GP6), or .gp (GP7/8) file."""
    if isinstance(path_or_bytes, (str, os.PathLike)):
        with open(path_or_bytes, 'rb') as source:
            return read_gtp(source, filename or os.fspath(path_or_bytes), encoding, audio_sink=audio_sink)
    if hasattr(path_or_bytes, 'read') and not getattr(path_or_bytes, 'seekable', lambda: False)():
        path_or_bytes = path_or_bytes.read()
    if isinstance(path_or_bytes, (bytes, bytearray)):
        magic = path_or_bytes[:4]
    else:
        here = path_or_bytes.tell()
        magic = path_or_bytes.read(4)
        path_or_bytes.seek(here)
    if magic in (b'BCFZ', b'BCFS'):
        data = path_or_bytes.read(_GPX_LIMIT + 1) if hasattr(path_or_bytes, 'read') else path_or_bytes
        if len(data) > _GPX_LIMIT:
            raise ValueError('GP6 archive exceeds 64 MiB')
        try:
            return _read_gpif(ET.fromstring(_gpx_score_xml(data)), filename)
        except (ET.ParseError, IndexError, KeyError) as exc:
            raise ValueError(f'Invalid GP6 score: {exc}') from exc
    if magic.startswith(b'PK') or os.path.splitext(filename)[1].lower() == '.gp':
        try:
            return _read_gp7_zip(path_or_bytes, filename, audio_sink=audio_sink)
        except (ET.ParseError, zipfile.BadZipFile, IndexError, KeyError, RuntimeError) as exc:
            raise ValueError(f'Invalid GP7/8 archive: {exc}') from exc
    if os.path.splitext(filename)[1].lower() == '.gpx':
        raise ValueError('Invalid GP6 archive: expected BCFZ or BCFS')

    song, used_enc = _parse_gp_with_encoding(path_or_bytes, encoding=encoding)
    if not song.tracks or not song.measureHeaders:
        raise ValueError('The score has no tracks or measures')

    # Measure headers
    key_name = _key_enum_to_name(song.key)
    measure_headers = []
    for h in song.measureHeaders:
        hk = _key_enum_to_name(h.keySignature) if h.keySignature else key_name
        mh = {
            'number': h.number,
            'timeSignature': {
                'num': h.timeSignature.numerator,
                'den': h.timeSignature.denominator.value,
            },
            'keySignature': hk,
            'keyMode': 'minor' if (h.keySignature or song.key).value[1] else 'major',
        }
        if h.marker and h.marker.title:
            c = h.marker.color
            color_hex = f'#{c.r:02x}{c.g:02x}{c.b:02x}' if c else '#38bdf8'
            mh['marker'] = {'title': h.marker.title, 'color': color_hex}
        if h.isRepeatOpen:
            mh['repeatOpen'] = True
        if h.repeatClose > 0:
            mh['repeatClose'] = int(h.repeatClose) + 1
        if h.repeatAlternative:
            mh['repeatAlternative'] = int(h.repeatAlternative)
        measure_headers.append(mh)

    first_ts = measure_headers[0]['timeSignature'] if measure_headers else {'num': 4, 'den': 4}

    tracks = []
    for ti, tr in enumerate(song.tracks):
        is_perc = bool(tr.isPercussionTrack) or tr.channel.isPercussionChannel
        pitched = any(s.value for s in tr.strings)
        tuning = [] if is_perc or not pitched else [s.value for s in tr.strings]
        clef = default_clef_for_tuning(tuning, is_perc)
        measures = []
        for mi, m in enumerate(tr.measures):
            voices = []
            for vi, voice in enumerate(m.voices):
                beats = []
                voices.append(beats)
                for b in voice.beats:
                    if b.status == gp.BeatStatus.empty and not b.notes:
                        continue
                    dur = {
                        'value': b.duration.value,
                        'dotted': bool(b.duration.isDotted),
                    }
                    tup = b.duration.tuplet
                    if tup and (tup.enters != 1 or tup.times != 1):
                        dur['tuplet'] = {'enters': tup.enters, 'times': tup.times}

                    is_rest = (b.status == gp.BeatStatus.rest) or (len(b.notes) == 0)
                    b_dict = {
                        'id': new_id('b'),
                        'duration': dur,
                        'isRest': is_rest,
                        'notes': [],
                    }
                    if b.effect:
                        be = {}
                        if b.effect.vibrato:
                            be['vibrato'] = True
                        if b.effect.stroke and b.effect.stroke.direction.name != 'none':
                            be['stroke'] = b.effect.stroke.direction.name
                        if b.effect.slapEffect == gp.SlapEffect.slapping:
                            be['slap'] = True
                        elif b.effect.slapEffect == gp.SlapEffect.popping:
                            be['pop'] = True
                        elif b.effect.slapEffect == gp.SlapEffect.tapping:
                            be['tapping'] = True
                        if b.effect.chord and b.effect.chord.name:
                            b_dict['chord'] = b.effect.chord.name
                        if b.effect.mixTableChange and b.effect.mixTableChange.tempo:
                            tv = b.effect.mixTableChange.tempo.value
                            if tv:
                                b_dict['tempo'] = int(tv)
                                # Reflect tempo change on header if beat 0
                                if mi < len(measure_headers) and len(beats) == 0:
                                    measure_headers[mi]['tempo'] = int(tv)
                                elif b.startInMeasure > 0:
                                    changes = measure_headers[mi].setdefault('tempoChanges', [])
                                    mark = {'position': float(b.startInMeasure / m.header.length),
                                            'bpm': int(tv), 'linear': False}
                                    if mark not in changes:
                                        changes.append(mark)
                        if be:
                            b_dict['effect'] = be
                    if b.text:
                        b_dict['text'] = b.text

                    graces = {}
                    for n in b.notes:
                        s_idx = max(0, min(len(tuning) - 1, n.string - 1)) if tuning else 0
                        midi = tuning[s_idx] + n.value + (tr.offset or 0) if tuning else n.value
                        ntype = _note_type_to_str(n.type)
                        ne = {}
                        if n.effect:
                            if n.effect.ghostNote:
                                ne['ghost'] = True
                                if ntype == 'normal':
                                    ntype = 'ghost'
                            if n.effect.hammer:
                                ne['hammer'] = True
                            if n.effect.vibrato:
                                ne['vibrato'] = True
                            if n.effect.palmMute:
                                ne['palmMute'] = True
                            if n.effect.letRing:
                                ne['letRing'] = True
                            if n.effect.accentuatedNote:
                                ne['accent'] = True
                            if n.effect.heavyAccentuatedNote:
                                ne['heavyAccent'] = True
                            if n.effect.staccato:
                                ne['staccato'] = True
                            if n.effect.trill:
                                ne['trill'] = True
                                ne['trillFret'] = n.effect.trill.fret
                            sl = _slide_to_str(n.effect.slides)
                            if sl:
                                ne['slide'] = sl
                                if len(n.effect.slides) > 1:
                                    ne['slides'] = [_slide_to_str([s]) for s in n.effect.slides]
                            if n.effect.grace:
                                grace = n.effect.grace
                                fret = max(0, grace.fret)
                                gnote = {'string': n.string, 'fret': fret,
                                         'midi': midi - n.value + fret,
                                         'type': 'dead' if grace.isDead else 'normal',
                                         'velocity': max(1, min(127, grace.velocity))}
                                if grace.transition == gp.GraceEffectTransition.slide:
                                    gnote['effect'] = {'slide': 'legato'}
                                if grace.transition == gp.GraceEffectTransition.hammer:
                                    gnote['effect'] = {'hammer': True}
                                graces.setdefault((grace.isOnBeat, grace.duration), []).append(gnote)
                            if n.effect.harmonic:
                                ne['harmonic'] = _harmonic_to_str(n.effect.harmonic)
                            if n.effect.bend and n.effect.bend.points:
                                max_val = max((pt.value for pt in n.effect.bend.points), default=0)
                                if max_val > 0:
                                    bend = n.effect.bend
                                    kind = {gp.BendType.bendRelease: 'release',
                                            gp.BendType.prebend: 'prebend',
                                            gp.BendType.prebendRelease: 'release'}.get(bend.type, 'bend')
                                    ne['bend'] = {'type': kind, 'semitones': max_val / 2}
                                    shape = [(0, max_val if kind == 'prebend' else 0), (6, max_val),
                                             (12, 0 if kind == 'release' else max_val)]
                                    if [(p.position, p.value) for p in bend.points] != shape:
                                        ne['bend']['points'] = [{'offset': p.position / 12,
                                                                 'semitones': p.value / 2} for p in bend.points]
                        nd = {
                            'string': n.string,
                            'fret': n.value,
                            'midi': midi,
                            'velocity': max(1, min(127, n.velocity)),
                            'type': ntype,
                        }
                        if ne:
                            nd['effect'] = ne
                        if vi:
                            nd['voice'] = vi
                        b_dict['notes'].append(nd)
                    for (on_beat, length), notes in graces.items():
                        beats.append({'id': new_id('b'), 'isRest': False, 'notes': notes,
                                      'duration': {'value': length, 'dotted': False},
                                      'graceNotes': 'OnBeat' if on_beat else 'BeforeBeat'})
                    beats.append(b_dict)
                # A GP5 second voice can carry precisely timed mix-table
                # changes on rests. The header already owns these events.
                if vi and not any(b['notes'] or b.get('text') or b.get('chord') for b in beats):
                    beats.clear()

            beats = combine_voices(voices, measure_headers[mi]['timeSignature'], fretted=bool(tuning))
            measures.append({'number': mi + 1, 'beats': beats})

        c = tr.color
        color_hex = TRACK_COLORS[ti % len(TRACK_COLORS)]
        if c:
            color_hex = f'#{c.r:02x}{c.g:02x}{c.b:02x}'

        tracks.append({
            'id': new_id('tr'),
            'name': tr.name or f'Track {ti + 1}',
            'instrument': tr.channel.instrument if tr.channel else (0 if is_perc else 33),
            'channel': 9 if is_perc else tr.channel.channel % 16,
            'isPercussion': is_perc,
            'clef': clef,
            'tuning': tuning,
            'fretCount': (tr.fretCount or 24) if tuning else 0,
            'capo': tr.offset or 0,
            'volume': tr.channel.volume if tr.channel else 100,
            'pan': tr.channel.balance if tr.channel else 64,
            'color': color_hex,
            'muted': bool(tr.isMute),
            'solo': bool(tr.isSolo),
            'measures': measures,
        })

    if song.lyrics and 1 <= song.lyrics.trackChoice <= len(tracks):
        lyric_track = tracks[song.lyrics.trackChoice - 1]
        for line in song.lyrics.lines:
            if line.lyrics:
                sung = (b for m in lyric_track['measures'][max(0, line.startingMeasure - 1):]
                        for b in m['beats'] if b['notes'] and not b.get('graceNotes'))
                for b, word in zip(sung, line.lyrics.split()):
                    if word != '-':
                        b['lyrics'] = word.replace('+', ' ')
                break
    return {
        'id': new_id('score'),
        'meta': {
            'title': song.title or os.path.splitext(os.path.basename(filename or 'Untitled'))[0],
            'subtitle': song.subtitle or '',
            'artist': song.artist or '',
            'album': song.album or '',
            'tab': song.tab or '',
            'copyright': song.copyright or '',
            'instructions': song.instructions or '',
            'comments': '\n'.join(song.notice) if song.notice else '',
            'tempo': int(song.tempo or 120),
            'keySignature': key_name,
            'keyMode': measure_headers[0]['keyMode'],
            'timeSignature': first_ts,
            'encoding': used_enc,
        },
        'measures': measure_headers,
        'tracks': tracks,
    }


def _expand_double_dots(beats):
    """GP has a single dot flag. Spell 7/4 as a dotted note plus a tied fourth."""
    for beat in beats:
        dur = beat.get('duration', {})
        if not dur.get('doubleDotted'):
            yield beat
            continue
        value = dur['value']
        if value > 32:
            raise ValueError('Double dot would require a note shorter than a 128th')
        first = {**dur, 'dotted': True, 'doubleDotted': False}
        yield {**beat, 'duration': first}
        notes = [{**n, 'type': 'tie'} for n in beat.get('notes', [])]
        yield {'duration': {**first, 'value': value * 4, 'dotted': False},
               'isRest': not notes, 'notes': notes}


def _with_native_graces(beats, tuning):
    """Attach a GP grace effect to its target string, outside the bar clock."""
    pending = []
    for beat in beats:
        if beat.get('graceNotes'):
            pending.append(beat)
            continue
        if pending:
            notes = [dict(n) for n in beat.get('notes', [])]
            # A GP grace is heard immediately before its principal note.
            # Only the last grace chord may attach. Earlier ones must precede
            # it explicitly, or a run on one string would be reversed.
            yield from pending[:-1]
            grace = pending[-1]
            for gn in grace['notes']:
                target = next((n for n in notes if '_grace' not in n and
                               (not tuning or n['string'] == gn['string'])), None)
                if target is None:
                    yield grace
                    notes = beat.get('notes', [])  # discard any partial attachment
                    break
                fx = gn.get('effect', {})
                transition = ('slide' if fx.get('slide') else 'hammer' if fx.get('hammer')
                              else 'bend' if fx.get('bend') else 'none')
                target['_grace'] = gp.GraceEffect(
                    duration=min(64, max(16, grace['duration']['value'])),
                    fret=gn['fret'] if tuning else gn['midi'], isDead=gn.get('type') == 'dead',
                    isOnBeat=grace['graceNotes'] == 'OnBeat', velocity=gn.get('velocity', 96),
                    transition=gp.GraceEffectTransition[transition])
            beat = {**beat, 'notes': notes}
            pending.clear()
        yield beat
    yield from pending


def _synthetic_strings(notes, previous, ti, mi):
    """GP resolves a tie by string only. Reserve previous pitches first so
    inserting a new chord tone before a tie cannot turn it into MIDI zero.
    """
    if len(notes) > 7:
        raise ValueError(f'Track {ti+1}, bar {mi+1}: GP3/4/5 support at most seven simultaneous notes')
    used = set()
    strings = {}
    for i, note in enumerate(notes):
        if note.get('type') == 'tie':
            for string, pitch in previous.items():
                if string not in used and pitch == note['midi']:
                    strings[i] = string
                    used.add(string)
                    break
    free = (s for s in range(1, 8) if s not in used)
    return [strings[i] if i in strings else next(free) for i in range(len(notes))]


def _tempo_rests(ticks):
    """Spell a rest interval exactly, including 1/5-beat GPIF automation offsets."""
    for enters, times in ((1, 1), (5, 4), (3, 2)):
        span = Fraction(ticks * enters, gp.Duration.quarterTime * times)
        rests = []
        for part in split_duration(span):
            ratio = part.get('tuplet', {})
            tup = gp.Tuplet(enters * ratio.get('enters', 1), times * ratio.get('times', 1))
            if not tup.isSupported():
                break
            rests.append(gp.Duration(part['value'], part['dotted'], tup))
        if sum(d.time for d in rests) == ticks:
            return rests
    raise ValueError('Cannot represent the GPIF tempo position in a GP5 voice')


def _write_inner_tempos(song, headers, version):
    """Place changes on real beat boundaries where available. GP5 allows a
    second voice of rests for events falling between every track's onsets.
    """
    for mi, header in enumerate(headers):
        length = song.measureHeaders[mi].length
        marks = {round(mark['position'] * length): int(mark['bpm'])
                 for mark in header.get('tempoChanges', []) if 0 < mark['position'] < 1}
        if not marks:
            continue
        onsets = {}
        for tr in song.tracks:
            tick = 0
            for beat in tr.measures[mi].voices[0].beats:
                onsets.setdefault(tick, beat)
                tick += beat.duration.time
        pending = {}
        for tick, bpm in sorted(marks.items()):
            if tick not in onsets:
                if version[0] >= 5:
                    pending[tick] = bpm
                    continue
                free = [t for t, b in onsets.items() if t and not b.effect.mixTableChange]
                if not free:
                    raise ValueError(f'Bar {mi+1}: export to GP5 to preserve the inner tempo change')
                tick = min(free, key=lambda t: abs(t - tick))
            onsets[tick].effect.mixTableChange = gp.MixTableChange(tempo=gp.MixTableItem(value=bpm))
        if pending:
            voice = song.tracks[0].measures[mi].voices[1]
            ticks = [0, *pending, length]
            for start, end in zip(ticks, ticks[1:]):
                for i, dur in enumerate(_tempo_rests(end - start)):
                    beat = gp.Beat(voice=voice, status=gp.BeatStatus.rest, duration=dur)
                    if start and not i:
                        beat.effect.mixTableChange = gp.MixTableChange(
                            tempo=gp.MixTableItem(value=pending[start]))
                    voice.beats.append(beat)


def write_gtp(score, out_path=None, version=(5, 1, 0), encoding=None):
    """Write a canonical Score dict to .gp3 / .gp4 / .gp5 binary bytes (and optionally file)."""
    enc = encoding or score.get('meta', {}).get('encoding') or _detect_encoding_for_score(score)
    meta = score.get('meta', {})
    enc = _gp_encoding(enc)
    if not score.get('measures') or not score.get('tracks'):
        raise ValueError('A score needs at least one track and one measure')
    if not encoding and enc != 'utf-8':
        # Validate only fields emitted by the binary writer. Stringifying a
        # complete long multitrack score creates a multi-megabyte duplicate.
        try:
            for field in ('title', 'subtitle', 'artist', 'album', 'tab', 'copyright', 'instructions', 'comments'):
                str(meta.get(field, '')).encode(enc)
            for header in score['measures']:
                str((header.get('marker') or {}).get('title', '')).encode(enc)
            for tr in score['tracks']:
                str(tr.get('name', '')).encode(enc)
                for bar in tr['measures']:
                    for beat in bar['beats']:
                        for field in ('lyrics', 'chord', 'text'):
                            if beat.get(field):
                                str(beat[field]).encode(enc)
        except UnicodeEncodeError:
            enc = 'utf-8'

    song = gp.Song()
    song.title = _safe_encode_text(meta.get('title', 'Untitled'), enc)
    song.subtitle = _safe_encode_text(meta.get('subtitle', ''), enc)
    song.artist = _safe_encode_text(meta.get('artist', ''), enc)
    song.album = _safe_encode_text(meta.get('album', ''), enc)
    song.tab = _safe_encode_text(meta.get('tab', 'Bass Pro'), enc)
    song.copyright = _safe_encode_text(meta.get('copyright', ''), enc)
    song.instructions = _safe_encode_text(meta.get('instructions', ''), enc)
    song.notice = []
    for line in meta.get('comments', '').splitlines():
        while line:
            chunk = _safe_encode_text(line[:255], enc)
            song.notice.append(chunk)
            line = line[len(chunk):]
    song.tempo = int(meta.get('tempo', 120))
    if not 1 <= song.tempo <= 1000:
        raise ValueError('Tempo must be between 1 and 1000 BPM')
    song.tempoName = 'Moderate'

    key_name = meta.get('keySignature', 'CMajor')
    current_mode = meta.get('keyMode', 'major')
    song.key = _gp_key(key_name, current_mode)

    headers = score.get('measures', [])
    song.measureHeaders = []
    current_ts = meta.get('timeSignature') or {'num': 4, 'den': 4}
    current_key = key_name
    used_endings = 0
    for i, mh in enumerate(headers):
        h = gp.MeasureHeader(number=i + 1)
        current_ts = mh.get('timeSignature') or current_ts
        ts = current_ts
        den_val = ts.get('den', 4)
        if den_val not in (1, 2, 4, 8, 16, 32, 64):
            raise ValueError(f'Unsupported meter in bar {i+1}')
        h.timeSignature = gp.TimeSignature(int(ts.get('num', 4)), gp.Duration(value=int(den_val)))
        current_key = mh.get('keySignature') or current_key
        current_mode = mh.get('keyMode') or current_mode
        h.keySignature = _gp_key(current_key, current_mode)
        if mh.get('marker') and mh['marker'].get('title'):
            h.marker = gp.Marker(title=_safe_encode_text(mh['marker']['title'], enc), color=_to_gp_color(mh['marker'].get('color')))
        if mh.get('repeatOpen'):
            h.isRepeatOpen = True
        if mh.get('repeatClose', 0) > 0:
            h.repeatClose = max(1, int(mh['repeatClose']) - 1)
        if mh.get('repeatAlternative'):
            h.repeatAlternative = int(mh['repeatAlternative'])
            mask = h.repeatAlternative
            if not 1 <= mask <= 255:
                raise ValueError(f'Bar {i+1}: choose endings 1–8')
            if version[0] < 5:
                # GP3/4 store the last pass number, not a bitmask. Readers
                # infer a consecutive range after all previous alternatives.
                cumulative = (1 << mask.bit_length()) - 1
                if used_endings & mask or used_endings | mask != cumulative:
                    raise ValueError(f'Bar {i+1}: GP3/4 require consecutive alternate endings. '
                                     'Export GP5 to preserve the selected endings.')
        # PyGuitarPro scans back through prior bars up to (excluding) the repeat start.
        used_endings = 0 if h.isRepeatOpen else used_endings | h.repeatAlternative
        song.measureHeaders.append(h)

    song.tracks = []
    used_channels = set()
    has_lyrics = False
    for ti, tr_d in enumerate(score.get('tracks', [])):
        is_perc = bool(tr_d.get('isPercussion'))
        tuning = [] if is_perc else (tr_d.get('tuning') or [])
        if len(tuning) > 7:
            raise ValueError(f"Track {ti + 1} has {len(tuning)} strings; GP3/GP4/GP5 support at most 7. Export to JSON or MusicXML to preserve it.")
        gp_strings = (
            [gp.GuitarString(i + 1, 0) for i in range(7)] if not tuning
            else [gp.GuitarString(i + 1, int(p)) for i, p in enumerate(tuning)]
        )
        tr = gp.Track(
            song=song,
            number=ti + 1,
            name=_safe_encode_text(tr_d.get('name', f'Track {ti + 1}'), enc, 40),
            fretCount=int(tr_d.get('fretCount', 24) or 24),
            strings=gp_strings,
            isPercussionTrack=is_perc,
            isMute=bool(tr_d.get('muted')), isSolo=bool(tr_d.get('solo')),
            color=_to_gp_color(tr_d.get('color')),
        )
        tr.offset = int(tr_d.get('capo', 0) or 0)
        ch = 9 if is_perc else int(tr_d.get('channel', ti))
        if not is_perc and (ch in used_channels or not 0 <= ch < 64 or ch % 16 == 9):
            ch = next((c for c in range(64) if c % 16 != 9 and c not in used_channels), None)
            if ch is None:
                raise ValueError('Too many instruments for GP MIDI channels')
        used_channels.add(ch)
        tr.channel.channel = tr.channel.effectChannel = ch
        tr.channel.instrument = int(tr_d.get('instrument', 0 if is_perc else 33))
        tr.channel.volume = max(0, min(127, int(tr_d.get('volume', 100))))
        tr.channel.balance = max(0, min(127, int(tr_d.get('pan', 64))))

        # Ensure track has enough measures matching headers
        src_measures = tr_d.get('measures', [])
        if not has_lyrics and version[0] >= 4:
            sung = [str(b.get('lyrics') or '-').replace(' ', '+')
                    for m in src_measures for b in m.get('beats', []) if b.get('notes') and not b.get('graceNotes')]
            if any(word != '-' for word in sung):
                song.lyrics.trackChoice = ti + 1
                song.lyrics.lines[0].startingMeasure = 1
                song.lyrics.lines[0].lyrics = ' '.join(sung)
                has_lyrics = True
        previous_strings = {}
        for mi in range(len(headers)):
            voice = tr.measures[mi].voices[0]
            m_d = src_measures[mi] if mi < len(src_measures) else {'beats': []}
            beats = []
            sig = song.measureHeaders[mi].timeSignature
            source = m_d.get('beats') or rest_beats({'num': sig.numerator, 'den': sig.denominator.value})
            for bd in _expand_double_dots(_with_native_graces(source, tuning)):
                b = gp.Beat(voice=voice)
                dur_d = bd.get('duration', {'value': 4, 'dotted': False})
                val = int(dur_d.get('value', 4))
                if val not in (1, 2, 4, 8, 16, 32, 64, 128):
                    raise ValueError(f'Bar {mi+1}: unsupported note value {val}')
                tup_d = dur_d.get('tuplet')
                tup = (
                    gp.Tuplet(enters=int(tup_d.get('enters', 3)), times=int(tup_d.get('times', 2)))
                    if tup_d and tup_d.get('enters', 1) > 1 else gp.Tuplet()
                )
                if not tup.isSupported():
                    raise ValueError(f'Bar {mi+1}: GP cannot encode {tup.enters}:{tup.times} tuplets')
                b.duration = gp.Duration(value=val, isDotted=bool(dur_d.get('dotted', False)), tuplet=tup)

                if bd.get('text'):
                    b.text = _safe_encode_text(bd['text'], enc)
                if bd.get('chord'):
                    # The canonical model stores a chord label, not a diagram.
                    b.effect.chord = gp.Chord(len(gp_strings),
                        name=_safe_encode_text(bd['chord'], enc), firstFret=0,
                        show=True, newFormat=False)
                be_d = bd.get('effect') or {}
                if be_d.get('stroke') in ('down', 'up'):
                    b.effect.stroke = gp.BeatStroke(gp.BeatStrokeDirection[be_d['stroke']], 32)
                if be_d.get('vibrato'):
                    b.effect.vibrato = True
                if be_d.get('slap'):
                    b.effect.slapEffect = gp.SlapEffect.slapping
                elif be_d.get('pop'):
                    b.effect.slapEffect = gp.SlapEffect.popping
                elif be_d.get('tapping'):
                    b.effect.slapEffect = gp.SlapEffect.tapping

                if bd.get('tempo') and (beats or not headers[mi].get('tempo')):
                    b.effect.mixTableChange = gp.MixTableChange(
                        tempo=gp.MixTableItem(value=int(bd['tempo']))
                    )

                notes_d = bd.get('notes', [])
                if bd.get('isRest') or not notes_d:
                    b.status = gp.BeatStatus.rest
                    b.notes = []
                else:
                    b.status = gp.BeatStatus.normal
                    gp_notes = []
                    used_strings = set()
                    if not tuning:
                        synthetic = _synthetic_strings(notes_d, previous_strings, ti, mi)
                    for ni, nd in enumerate(notes_d):
                        if not tuning:
                            s_num = synthetic[ni]
                        else:
                            s_num = int(nd.get('string', 1))
                            if not 1 <= s_num <= len(gp_strings):
                                raise ValueError(f'Track {ti + 1}, bar {mi + 1}: note string {s_num} is outside the tuning')
                            if s_num in used_strings:
                                raise ValueError(f'Track {ti + 1}, bar {mi + 1}: simultaneous notes cannot share a string in GP3/4/5')
                        used_strings.add(s_num)
                        fret = int(nd.get('fret', 0) if tuning else nd['midi'])
                        if not 0 <= fret < 100:
                            raise ValueError(f'Track {ti+1}, bar {mi+1}: GP cannot represent fret {fret}')
                        if tuning and tuning[s_num-1] + tr.offset + fret != nd.get('midi'):
                            raise ValueError(f'Track {ti+1}, bar {mi+1}: pitch {nd.get("midi")} does not match TAB. Check tuning/range or export MusicXML.')
                        nt_str = nd.get('type', 'normal')
                        if nt_str == 'tie' and previous_strings.get(s_num) != nd['midi']:
                            # An orphan tie cannot be encoded safely. Sound the
                            # written pitch instead of an unrelated prior string.
                            nt_str = 'normal'
                        previous_strings[s_num] = nd['midi']
                        ntype = {
                            'tie': gp.NoteType.tie,
                            'dead': gp.NoteType.dead,
                        }.get(nt_str, gp.NoteType.normal)
                        vel = max(1, min(127, int(nd.get('velocity', gp.Velocities.forte))))
                        gn = gp.Note(beat=b, value=fret, string=s_num, velocity=vel, type=ntype)
                        if '_grace' in nd:
                            gn.effect.grace = nd['_grace']
                        ne_d = nd.get('effect') or {}
                        if nt_str == 'ghost' or ne_d.get('ghost'):
                            gn.effect.ghostNote = True
                        if ne_d.get('trill'):
                            gn.effect.trill = gp.TrillEffect(int(ne_d.get('trillFret', fret + 2)), gp.Duration(value=16))
                        if ne_d.get('hammer'):
                            gn.effect.hammer = True
                        if ne_d.get('vibrato'):
                            gn.effect.vibrato = True
                        if ne_d.get('palmMute') or be_d.get('palmMute'):
                            gn.effect.palmMute = True
                        if ne_d.get('letRing') or be_d.get('letRing'):
                            gn.effect.letRing = True
                        if ne_d.get('accent') or (ne_d.get('heavyAccent') and version[0] < 5):
                            gn.effect.accentuatedNote = True
                        if ne_d.get('heavyAccent'):
                            gn.effect.heavyAccentuatedNote = True
                        if ne_d.get('staccato'):
                            gn.effect.staccato = True
                        sl = ne_d.get('slide')
                        if sl:
                            slide_types = {
                                'shift': gp.SlideType.shiftSlideTo,
                                'legato': gp.SlideType.legatoSlideTo,
                                'inBelow': gp.SlideType.intoFromBelow,
                                'inAbove': gp.SlideType.intoFromAbove,
                                'outDown': gp.SlideType.outDownwards,
                                'outUp': gp.SlideType.outUpwards,
                            }
                            slides = ne_d.get('slides') if version[0] >= 5 else None
                            gn.effect.slides = [slide_types.get(s, gp.SlideType.shiftSlideTo)
                                                for s in (slides or [sl])]
                        harm = ne_d.get('harmonic')
                        if harm == 'natural':
                            gn.effect.harmonic = gp.NaturalHarmonic()
                        elif harm == 'artificial':
                            gn.effect.harmonic = gp.ArtificialHarmonic()
                        elif harm == 'pinch':
                            gn.effect.harmonic = gp.PinchHarmonic()
                        elif harm == 'tap':
                            gn.effect.harmonic = gp.TappedHarmonic(round(ne_d.get('harmonicFret', fret + 12)))
                        elif harm == 'semi':
                            gn.effect.harmonic = gp.SemiHarmonic()
                        bend = ne_d.get('bend')
                        if bend and bend.get('semitones', 0) > 0:
                            # GP's raw point units are 25 cents. PyGuitarPro
                            # scales these to integers, two per semitone.
                            amount = int(round(float(bend['semitones']) * 2))
                            shape = {'release': gp.BendType.bendRelease, 'prebend': gp.BendType.prebend}.get(
                                bend.get('type'), gp.BendType.bend)
                            gn.effect.bend = gp.BendEffect(
                                type=shape, value=amount * 25,
                                points=[
                                    gp.BendPoint(0, amount if shape == gp.BendType.prebend else 0),
                                    gp.BendPoint(6, amount),
                                    gp.BendPoint(12, 0 if shape == gp.BendType.bendRelease else amount),
                                ],
                            )
                            if bend.get('points'):
                                gn.effect.bend.points = [
                                    gp.BendPoint(round(p['offset'] * 12), round(p['semitones'] * 2))
                                    for p in bend['points']
                                ]
                        gp_notes.append(gn)
                    b.notes = gp_notes
                beats.append(b)

            # A bar-level edit supersedes an imported beat-zero mix-table change.
            if headers[mi].get('tempo') and ti == 0 and beats:
                beats[0].effect.mixTableChange = gp.MixTableChange(
                    tempo=gp.MixTableItem(value=int(headers[mi]['tempo']))
                )

            voice.beats = beats
        song.tracks.append(tr)

    _write_inner_tempos(song, headers, version)
    # Calculate measure start ticks
    t = 0
    for h in song.measureHeaders:
        h.start = t
        t += h.length

    buf = io.BytesIO()
    if version == (3, 0, 0):
        _KeyAwareGP3Writer(buf, enc, version='FICHIER GUITAR PRO v3.00', versionTuple=version).writeSong(song)
    else:
        gp.write(song, buf, version=version, encoding=enc)
    raw = buf.getvalue()
    if out_path:
        with open(out_path, 'wb') as fh:
            fh.write(raw)
    return raw, enc


_PPQ = 960


def _headers(score):
    meta = score['meta']
    key = meta.get('keySignature', 'CMajor')
    meter = meta.get('timeSignature', {'num': 4, 'den': 4})
    for i, h in enumerate(score['measures']):
        meter = h.get('timeSignature') or meter
        key = h.get('keySignature') or key
        header = {**h, 'keySignature': key, 'timeSignature': meter}
        if i == 0:
            header.setdefault('tempo', meta.get('tempo', 120))
        yield header


def _variable_length(value):
    if not 0 <= value <= 0xfffffff:
        raise ValueError('MIDI delta time is outside the four-byte range')
    result = [value & 127]
    while value >> 7:
        value >>= 7
        result.append(128 | (value & 127))
    return bytes(reversed(result))


def _meta_event(code, data):
    data = data.encode('utf-8') if isinstance(data, str) else data
    return bytes((255, code)) + _variable_length(len(data)) + data


def _smf_track(events, length):
    # Preserve insertion order at equal times, e.g. note-offs before retriggers.
    payload = bytearray()
    now = 0
    for tick, data in sorted(events, key=lambda event: event[0]):
        payload.extend(_variable_length(tick - now))
        payload.extend(data)
        now = tick
    payload.extend(_variable_length(max(0, length - now)))
    payload.extend(b'\xff\x2f\x00')
    return b'MTrk' + struct.pack('>I', len(payload)) + payload


def _midi_channels(tracks):
    used = set()
    for ti, tr in enumerate(tracks):
        if tr.get('isPercussion'):
            yield 9
            continue
        ch = int(tr.get('channel', ti))
        if ch in used or ch == 9 or not 0 <= ch < 16:
            ch = next((i for i in range(16) if i != 9 and i not in used), None)
        if ch is None:
            raise ValueError('MIDI supports at most 15 independent pitched channels and a drum kit')
        used.add(ch)
        yield ch


def export_midi_bytes(score):
    """SMF type 1 with synchronized parts and conductor events, in written order."""
    headers = list(_headers(score))
    starts = [0]
    conductor = [(0, _meta_event(3, score['meta'].get('title', 'Untitled')))]
    tempos = {}
    for i, h in enumerate(headers):
        tick = starts[-1]
        ts = h['timeSignature']
        if not i or ts != headers[i-1]['timeSignature']:
            conductor.append((tick, _meta_event(0x58, bytes((ts['num'], ts['den'].bit_length() - 1, 24, 8)))))
        if (not i or h['keySignature'] != headers[i-1]['keySignature']
                or h.get('keyMode') != headers[i-1].get('keyMode')):
            fifths = KEY_SIGNATURES[h['keySignature']]['fifths']
            conductor.append((tick, _meta_event(0x59, struct.pack('bb', fifths, int(h.get('keyMode') == 'minor')))))
        if h.get('tempo'):
            tempos[tick] = h['tempo']
        for change in h.get('tempoChanges', []):
            if change['position'] > 0:
                tempos[tick + round(_PPQ * meter_quarters(ts) * change['position'])] = change['bpm']
        if h.get('marker'):
            conductor.append((tick, _meta_event(6, h['marker']['title'])))
        starts.append(tick + round(_PPQ * meter_quarters(ts)))
    chunks = []
    for tr, ch in zip(score['tracks'], _midi_channels(score['tracks'])):
        events = [(0, _meta_event(3, tr.get('name', 'Track'))),
                  (0, bytes((0xc0 | ch, int(tr.get('instrument', 0))))),
                  (0, bytes((0xb0 | ch, 7, int(tr.get('volume', 100))))),
                  (0, bytes((0xb0 | ch, 10, int(tr.get('pan', 64)))))]
        active = {}
        for mi, measure in enumerate(tr['measures']):
            offset = 0.0
            for beat in measure['beats']:
                start = starts[mi] + round(offset * _PPQ)
                offset += duration_to_quarters(beat['duration'])
                end = starts[mi] + round(offset * _PPQ)
                if beat.get('tempo') and (start != starts[mi] or not score['measures'][mi].get('tempo')):
                    tempos[start] = beat['tempo']
                if beat.get('lyrics'):
                    events.append((start, _meta_event(5, beat['lyrics'])))
                if beat.get('isRest'):
                    continue
                for note in beat['notes']:
                    pitch = int(note['midi'])
                    key = (pitch, note.get('string', 1))
                    prior = active.get(key)
                    if note.get('type') == 'tie' and prior is not None and events[prior][0] == start:
                        events[prior] = (end, events[prior][1])
                        continue
                    velocity = max(1, min(127, int(note.get('velocity', 96))))
                    events.append((start, bytes((0x90 | ch, pitch, velocity))))
                    active[key] = len(events)
                    events.append((end, bytes((0x80 | ch, pitch, 0))))
        chunks.append(_smf_track(events, starts[-1]))
    for tick, bpm in tempos.items():
        micros = min(0xffffff, max(1, round(60000000 / bpm)))
        conductor.append((tick, _meta_event(0x51, micros.to_bytes(3, 'big'))))
    return (b'MThd' + struct.pack('>IHHH', 6, 1, len(chunks) + 1, _PPQ)
            + _smf_track(conductor, starts[-1]) + b''.join(chunks))


def _tag(parent, name, value=None, **attrs):
    el = ET.SubElement(parent, name, {k.replace('_', '-'): str(v) for k, v in attrs.items()})
    if value is not None:
        el.text = str(value)
    return el


def _spell(parent, midi, flat=False, prefix=''):
    names = ('C Db D Eb E F Gb G Ab A Bb B' if flat else 'C C# D D# E F F# G G# A A# B').split()
    name = names[midi % 12]
    _tag(parent, prefix + 'step', name[0])
    if len(name) > 1:
        _tag(parent, prefix + 'alter', -1 if flat else 1)
    _tag(parent, prefix + 'octave', midi // 12 - 1)


_XML_TYPES = {1: 'whole', 2: 'half', 4: 'quarter', 8: 'eighth', 16: '16th', 32: '32nd', 64: '64th', 128: '128th'}
_CLEFS = {'bass': ('F', 4), 'alto': ('C', 3), 'tenor': ('C', 4), 'percussion': ('percussion', 2)}
_KINDS = {'': 'major', 'm': 'minor', '7': 'dominant', 'm7': 'minor-seventh',
          'maj7': 'major-seventh', 'sus2': 'suspended-second', 'sus4': 'suspended-fourth',
          'dim': 'diminished', 'aug': 'augmented', '5': 'power', '6': 'major-sixth',
          'm6': 'minor-sixth', '9': 'dominant-ninth', 'm9': 'minor-ninth', 'maj9': 'major-ninth'}


def _write_harmony(mm, label):
    match = re.fullmatch(r'([A-G][#b]?)([^/]*)(?:/([A-G][#b]?))?', label)
    if not match:
        _tag(_tag(_tag(mm, 'direction'), 'direction-type'), 'words', label)
        return
    el = _tag(mm, 'harmony')
    for tag, name in [('root', match[1]), ('bass', match[3])]:
        if not name:
            continue
        p = _tag(el, tag)
        _tag(p, tag + '-step', name[0])
        if len(name) > 1:
            _tag(p, tag + '-alter', 1 if name[1] == '#' else -1)
        if tag == 'root':
            _tag(el, 'kind', _KINDS.get(match[2], 'other'), text=match[2])


def _read_harmony(el):
    def step(name):
        value = el.findtext(f'{name}/{name}-step', '')
        alter = int(float(el.findtext(f'{name}/{name}-alter', '0')))
        return value + ('#' * alter if alter > 0 else 'b' * -alter)
    kind = el.find('kind')
    suffix = ''
    if kind is not None:
        suffix = kind.get('text') or next((s for s, v in _KINDS.items() if v == kind.text), '')
    bass = step('bass')
    return step('root') + suffix + ('/' + bass if bass else '')


def _xml_notes(mm, tr, pid, beat, following, flat):
    d = beat['duration']
    notes = [None] if beat.get('isRest') or not beat.get('notes') else beat['notes']
    for idx, n in enumerate(notes):
        xml = _tag(mm, 'note')
        if n:
            xml.set('dynamics', str(round(n.get('velocity', 96) * 100 / 90, 3)))
        if idx:
            _tag(xml, 'chord')
        if not n:
            _tag(xml, 'rest')
        elif tr.get('isPercussion'):
            u = _tag(xml, 'unpitched')
            _tag(u, 'display-step', 'C')
            _tag(u, 'display-octave', 5)
        else:
            _spell(_tag(xml, 'pitch'), n['midi'], flat)
        _tag(xml, 'duration', max(1, round(_PPQ * duration_to_quarters(d))))
        ties = []
        if n:
            if n.get('type') == 'tie':
                ties.append('stop')
            if (n['midi'], n.get('string')) in following:
                ties.append('start')
            for k in ties:
                _tag(xml, 'tie', type=k)
            if tr.get('isPercussion'):
                _tag(xml, 'instrument', id=f'{pid}-I{n["midi"] + 1}')
        _tag(xml, 'type', _XML_TYPES[d['value']])
        for _ in range(2 if d.get('doubleDotted') else int(bool(d.get('dotted')))):
            _tag(xml, 'dot')
        if d.get('tuplet'):
            ratio = _tag(xml, 'time-modification')
            _tag(ratio, 'actual-notes', d['tuplet']['enters'])
            _tag(ratio, 'normal-notes', d['tuplet']['times'])
        if n and n.get('type') in ('dead', 'ghost'):
            _tag(xml, 'notehead', 'x' if n['type'] == 'dead' else 'normal',
                 parentheses='yes' if n['type'] == 'ghost' else 'no')
        if n and (tr.get('tuning') or ties or n.get('effect')):
            marks = _tag(xml, 'notations')
            for k in ties:
                _tag(marks, 'tied', type=k)
            fx = n.get('effect') or {}
            if tr.get('tuning') or fx.get('harmonic') or fx.get('bend'):
                tech = _tag(marks, 'technical')
                if tr.get('tuning'):
                    _tag(tech, 'string', n['string'])
                    _tag(tech, 'fret', n['fret'])
                if fx.get('harmonic'):
                    _tag(_tag(tech, 'harmonic'), 'natural' if fx['harmonic'] == 'natural' else 'artificial')
                if fx.get('bend'):
                    _tag(_tag(tech, 'bend'), 'bend-alter', fx['bend']['semitones'])
            if fx.get('staccato') or fx.get('accent'):
                articulations = _tag(marks, 'articulations')
                if fx.get('staccato'):
                    _tag(articulations, 'staccato')
                if fx.get('accent'):
                    _tag(articulations, 'accent')
        if not idx and beat.get('lyrics'):
            _tag(_tag(xml, 'lyric'), 'text', beat['lyrics'])


def export_musicxml_bytes(score):
    """Write MusicXML 4 partwise in memory. Notes carry sounding pitch and TAB."""
    root = ET.Element('score-partwise', version='4.0')
    _tag(_tag(root, 'work'), 'work-title', score['meta'].get('title', 'Untitled'))
    _tag(_tag(root, 'identification'), 'creator', score['meta'].get('artist', ''), type='composer')
    parts = _tag(root, 'part-list')
    headers = list(_headers(score))
    for ti, tr in enumerate(score['tracks']):
        pid = f'P{ti+1}'
        name = tr.get('name', f'Track {ti+1}')
        st = _tag(parts, 'score-part', id=pid)
        _tag(st, 'part-name', name)
        flat_beats = [b for m in tr['measures'] for b in m['beats']]
        drum = tr.get('isPercussion')
        pitches = sorted({n['midi'] for b in flat_beats for n in b['notes']}) if drum else [0]
        for pitch in pitches:
            _tag(_tag(st, 'score-instrument', id=f'{pid}-I{pitch+1}'), 'instrument-name', name)
        for pitch in pitches:
            inst = _tag(st, 'midi-instrument', id=f'{pid}-I{pitch+1}')
            _tag(inst, 'midi-channel', 10 if drum else tr.get('channel', 0) + 1)
            _tag(inst, 'midi-program', tr.get('instrument', 0) + 1)
            if drum:
                _tag(inst, 'midi-unpitched', pitch + 1)
            _tag(inst, 'volume', round(tr.get('volume', 100) * 100 / 127, 3))
            _tag(inst, 'pan', (tr.get('pan', 64) - 64) * 90 / 64)
        part = _tag(root, 'part', id=pid)
        cursor = 0
        for mi, h in enumerate(headers):
            mm = _tag(part, 'measure', number=mi+1)
            key = KEY_SIGNATURES[h['keySignature']]['fifths']
            ts = h['timeSignature']
            if h.get('repeatOpen') or h.get('repeatAlternative'):
                left = _tag(mm, 'barline', location='left')
                if h.get('repeatAlternative'):
                    endings = ', '.join(str(i + 1) for i in range(8) if h['repeatAlternative'] & (1 << i))
                    _tag(left, 'ending', type='start', number=endings)
                if h.get('repeatOpen'):
                    _tag(left, 'repeat', direction='forward')
            key_change = not mi or h['keySignature'] != headers[mi-1]['keySignature']
            time_change = not mi or ts != headers[mi-1]['timeSignature']
            if key_change or time_change:
                att = _tag(mm, 'attributes')
                if not mi:
                    _tag(att, 'divisions', _PPQ)
                if key_change:
                    _tag(_tag(att, 'key'), 'fifths', key)
                if time_change:
                    meter = _tag(att, 'time')
                    _tag(meter, 'beats', ts['num'])
                    _tag(meter, 'beat-type', ts['den'])
                if not mi:
                    clef, line = _CLEFS.get(tr.get('clef'), ('G', 2))
                    c = _tag(att, 'clef')
                    _tag(c, 'sign', clef)
                    _tag(c, 'line', line)
                    if tr.get('clef') == 'treble_8vb':
                        _tag(c, 'clef-octave-change', -1)
                    if tr.get('tuning'):
                        details = _tag(att, 'staff-details')
                        for idx, midi in enumerate(reversed(tr['tuning'])):
                            _spell(_tag(details, 'staff-tuning', line=idx+1), midi, prefix='tuning-')
                        if tr.get('capo'):
                            _tag(details, 'capo', tr['capo'])
            if h.get('marker'):
                _tag(_tag(_tag(mm, 'direction'), 'direction-type'), 'rehearsal', h['marker']['title'])
            if h.get('tempo'):
                _tag(mm, 'sound', tempo=h['tempo'])
            for bi, beat in enumerate(tr['measures'][mi]['beats']):
                cursor += 1
                if beat.get('chord'):
                    _write_harmony(mm, beat['chord'])
                if beat.get('tempo') and (bi or not score['measures'][mi].get('tempo')):
                    _tag(mm, 'sound', tempo=beat['tempo'])
                if beat.get('text'):
                    _tag(_tag(_tag(mm, 'direction'), 'direction-type'), 'words', beat['text'])
                following = {(n['midi'], n.get('string')) for n in flat_beats[cursor]['notes']
                             if n.get('type') == 'tie'} if cursor < len(flat_beats) else set()
                _xml_notes(mm, tr, pid, beat, following, key < 0)
            if h.get('repeatClose') or h.get('repeatAlternative'):
                right = _tag(mm, 'barline', location='right')
                if h.get('repeatAlternative'):
                    _tag(right, 'ending', type='stop', number=endings)
                if h.get('repeatClose'):
                    _tag(right, 'repeat', direction='backward', times=h['repeatClose'])
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


def _track(name, program, channel, percussion=False, tuning=None, capo=0, clef=None, volume=100, pan=64):
    if percussion or channel == 9:
        percussion, tuning, channel, clef = True, [], 9, 'percussion'
    elif tuning is None:
        tuning = (default_tuning_for_strings(4) if 32 <= program <= 39
                  else default_tuning_for_strings(6) if 24 <= program <= 31 else [])
    return {'id': new_id('tr'), 'instrument': program, 'channel': channel, 'name': name,
            'clef': clef or default_clef_for_tuning(tuning, percussion),
            'isPercussion': percussion, 'tuning': tuning, 'capo': capo, 'fretCount': 24 if tuning else 0,
            'volume': volume, 'pan': pan, 'color': TRACK_COLORS[channel % len(TRACK_COLORS)],
            'solo': False, 'muted': False, 'measures': []}


def _finish_import(headers, tracks, title, artist=''):
    if not headers or not tracks:
        raise ValueError('Score has no tracks or measures')
    for i, tr in enumerate(tracks):
        for j, h in enumerate(headers):
            if j >= len(tr['measures']):
                tr['measures'].append({'number': j+1, 'beats': []})
            m = tr['measures'][j]
            if not m['beats']:
                m['beats'] = rest_beats(h['timeSignature'])
        tuning = tr['tuning']
        if tuning and any(not 1 <= n['string'] <= len(tuning) or
                          tuning[n['string']-1] + tr['capo'] + n['fret'] != n['midi']
                          for m in tr['measures'] for b in m['beats'] for n in b['notes']):
            keep_clef = tr['clef']
            tracks[i] = refinger_track(tr)
            tracks[i]['clef'] = keep_clef
    first = headers[0]
    return {'id': new_id('score'), 'meta': {
        'title': title, 'artist': artist, 'tab': '', 'tempo': first.get('tempo', 120),
        'keySignature': first['keySignature'], 'timeSignature': first['timeSignature'],
        'subtitle': '', 'album': '', 'instructions': '', 'copyright': '', 'comments': '', 'encoding': 'gbk'},
        'measures': headers, 'tracks': tracks}


def _timeline_beats(events, annotations, length, division):
    """Slice overlapping notes at their boundaries. Preserve rests between attacks."""
    onset = defaultdict(list)
    boundaries = {0, length, *annotations}
    for start, stop, note, dur in events:
        if start < 0 or stop <= start:
            continue
        boundaries.update((start, stop))
        onset[start].append((stop, note, dur))
    points = sorted(boundaries)
    notes, beats = [], []
    for start, end in zip(points, points[1:]):
        notes = [(stop, n) for stop, n in notes if stop > start]
        duration = None
        for stop, n, dur in onset[start]:
            if n:
                notes.append((stop, n))
            if stop == end:
                duration = dur
        durations = [duration] if duration else split_duration(Fraction(end - start, division))
        extra = annotations.get(start, {})
        for d in durations:
            chord = []
            for stop, n in notes:
                nd = dict(n)
                nd.setdefault('string', len(chord) + 1)
                chord.append(nd)
            beats.append({'id': new_id('b'), 'notes': chord, 'isRest': not chord,
                          'duration': d, **extra})
            notes = [(stop, {**n, 'type': 'tie'}) for stop, n in notes]
            extra = {}
    return beats


def _decode_midi_text(data):
    for enc in ENCODINGS_TRY:
        try:
            return data.decode(enc).strip('\x00')
        except UnicodeDecodeError:
            continue
    return ''


def _read_midi(data, title):
    """Use music21's byte reader; retain original channels, dynamics and meta events."""
    from music21 import midi
    mf = midi.MidiFile()
    mf.readstr(data)
    ppq = mf.ticksPerQuarterNote
    if ppq <= 0 or mf.format not in (0, 1):
        raise ValueError('Expected format 0 or 1 MIDI with ticks per quarter')
    meta = midi.MetaEvents
    voice = midi.ChannelVoiceMessages
    changes = defaultdict(dict)
    tracks = {}
    last_tick = 0
    for ti, mt in enumerate(mf.tracks):
        tick = 0
        active = defaultdict(list)
        name = ''
        lyrics = {}
        for event in mt.events:
            if isinstance(event, midi.DeltaTime):
                tick += event.time
                continue
            kind = event.type
            if kind == meta.SEQUENCE_TRACK_NAME:
                name = _decode_midi_text(event.data)
                if not ti and name:
                    title = name
            elif kind == meta.TIME_SIGNATURE:
                num, power = event.data[:2]
                if num < 1 or power > 6:
                    raise ValueError('Invalid MIDI meter')
                changes[tick]['timeSignature'] = {'num': num, 'den': 1 << power}
            elif kind == meta.KEY_SIGNATURE:
                changes[tick]['keySignature'] = FIFTHS_TO_KEY.get(struct.unpack('b', event.data[:1])[0], 'CMajor')
            elif kind == meta.SET_TEMPO:
                micros = int.from_bytes(event.data, 'big')
                if micros > 0:
                    changes[tick]['tempo'] = max(1, min(1000, round(60000000 / micros)))
            elif kind == meta.MARKER:
                changes[tick]['marker'] = {'title': _decode_midi_text(event.data), 'color': TRACK_COLORS[0]}
            elif kind == meta.LYRIC:
                lyrics[tick] = _decode_midi_text(event.data)
            elif kind in (voice.PROGRAM_CHANGE, voice.CONTROLLER_CHANGE, voice.NOTE_ON, voice.NOTE_OFF):
                ch = event.channel - 1
                key = (ti, ch)
                if key not in tracks:
                    tracks[key] = {'track': _track(name or f'Track {len(tracks)+1}', 0, ch),
                                   'events': [], 'lyrics': lyrics}
                part = tracks[key]
                if kind == voice.PROGRAM_CHANGE:
                    tr = part['track']
                    if not part['events']:
                        part['track'] = _track(tr['name'], int(event.data), ch, volume=tr['volume'], pan=tr['pan'])
                elif kind == voice.CONTROLLER_CHANGE:
                    if event.parameter1 in (7, 10):
                        part['track']['volume' if event.parameter1 == 7 else 'pan'] = event.parameter2
                elif event.isNoteOn():
                    active[ch, event.pitch].append((tick, event.velocity))
                elif event.isNoteOff() and active[ch, event.pitch]:
                    start, velocity = active[ch, event.pitch].pop(0)
                    nd = {'midi': event.pitch, 'fret': event.pitch, 'velocity': velocity, 'type': 'normal'}
                    part['events'].append((start, max(start+1, tick), nd))
        last_tick = max(last_tick, tick)
    if not tracks:
        raise ValueError('MIDI contains no playable tracks')

    # Build a global bar grid, including a possible shortened bar before a meter change.
    starts = [0]
    headers = []
    meter = {'num': 4, 'den': 4}
    key = 'CMajor'
    ticks = sorted(changes)
    ci = 0
    annotations = []
    while starts[-1] < last_tick or not headers:
        if len(headers) > 10000:
            raise ValueError('MIDI exceeds 10000 measures')
        start = starts[-1]
        change = changes.get(start, {})
        meter = change.get('timeSignature', meter)
        key = change.get('keySignature', key)
        h = {'number': len(headers)+1, 'timeSignature': meter, 'keySignature': key, **change}
        end = start + max(1, round(meter_quarters(meter) * ppq))
        extra = {}
        while ci < len(ticks) and ticks[ci] < end:
            t = ticks[ci]
            if t > start:
                if 'timeSignature' in changes[t] or 'keySignature' in changes[t]:
                    end = t
                    break
                if 'tempo' in changes[t]:
                    extra[t-start] = {'tempo': changes[t]['tempo']}
                if 'marker' in changes[t]:
                    h['marker'] = changes[t]['marker']
            ci += 1
        annotations.append(extra)
        headers.append(h)
        starts.append(end)
    result = []
    for source in tracks.values():
        tr = source['track']
        events = sorted(source['events'], key=lambda e: e[0])
        idx, active = 0, []
        for mi, (start, end) in enumerate(zip(starts, starts[1:])):
            active = [e for e in active if e[1] > start]
            while idx < len(events) and events[idx][0] < end:
                active.append(events[idx])
                idx += 1
            pieces = []
            extra = {k: dict(v) for k, v in annotations[mi].items()}
            for a, b, n in active:
                if a in source['lyrics'] and a >= start:
                    extra.setdefault(a-start, {})['lyrics'] = source['lyrics'][a]
                # Quantize performed notes to the nearest binary or triplet subdivision.
                left = max(0, a - start)
                right = min(end, b) - start
                grid = ppq / 48
                left = round(round(left / grid) * grid)
                right = max(left + 1, round(round(right / grid) * grid))
                pieces.append((left, right, {**n, 'type': 'tie' if a < start else 'normal'}, None))
            beats = _timeline_beats(pieces, extra, end-start, ppq)
            tr['measures'].append({'number': mi+1, 'beats': beats})
        result.append(tr)
    return _finish_import(headers, result, title)


def _xml_pitch(parent, prefix=''):
    name = parent.findtext(prefix + 'step', 'C')
    alter = round(float(parent.findtext(prefix + 'alter', '0')))
    octave = int(parent.findtext(prefix + 'octave', '4'))
    return 12 * (octave + 1) + 'C D EF G A B'.index(name) + alter


def _xml_tracks(root):
    for i, part in enumerate(root.findall('part')):
        pid = part.get('id')
        info = next((p for p in root.findall('part-list/score-part') if p.get('id') == pid), None)
        if info is None:
            info = ET.Element('score-part')
        instruments = info.findall('midi-instrument')
        name = info.findtext('part-name') or f'Track {i+1}'
        drums = {x.get('id'): int(x.findtext('midi-unpitched')) - 1 for x in instruments
                 if x.find('midi-unpitched') is not None}
        ch = int(info.findtext('midi-instrument/midi-channel') or (i % 15 + 1 + (i % 15 >= 9))) - 1
        default_program = 33 if re.search(r'bass|贝斯', name, re.I) else 25 if re.search(r'guitar|吉他', name, re.I) else 0
        program = int(info.findtext('midi-instrument/midi-program') or default_program + 1) - 1
        volume = round(float(info.findtext('midi-instrument/volume', '78.74')) * 127 / 100)
        pan = min(127, round(64 + float(info.findtext('midi-instrument/pan', '0')) * 64 / 90))
        details = part.find('measure/attributes/staff-details')
        tuning, capo = None, 0
        if details is not None:
            tunings = sorted(details.findall('staff-tuning'), key=lambda e: int(e.get('line', 1)), reverse=True)
            tuning = [_xml_pitch(el, 'tuning-') for el in tunings] or None
            capo = int(details.findtext('capo', '0'))
        clef_node = part.find('measure/attributes/clef')
        clef = None
        if clef_node is not None:
            sign = clef_node.findtext('sign')
            clef = {'F': 'bass', 'C': 'alto' if clef_node.findtext('line') == '3' else 'tenor',
                    'G': 'treble_8vb' if clef_node.findtext('clef-octave-change') == '-1' else 'treble'}.get(sign)
        tr = _track(name, program, ch, bool(drums), tuning, capo, clef, volume, pan)
        yield part, tr, drums


def _xml_note(el, drums, transpose):
    if el.find('rest') is not None:
        return None
    pitch = el.find('pitch')
    instrument = el.find('instrument')
    if instrument is not None and instrument.get('id') in drums:
        midi = drums[instrument.get('id')]
    elif pitch is not None:
        midi = _xml_pitch(pitch) + transpose
    elif el.find('unpitched') is not None:
        midi = _xml_pitch(el.find('unpitched'), 'display-')
    else:
        return None
    typ = 'normal'
    if el.find('tie[@type="stop"]') is not None or el.find('notations/tied[@type="stop"]') is not None:
        typ = 'tie'
    elif el.findtext('notehead') in ('x', 'cross'):
        typ = 'dead'
    elif el.find('notehead[@parentheses="yes"]') is not None:
        typ = 'ghost'
    fret = int(el.findtext('notations/technical/fret') or midi)
    velocity = round(float(el.get('dynamics', '106.667')) * .9)
    nd = {'midi': midi, 'fret': fret, 'velocity': min(127, max(1, velocity)), 'type': typ}
    string = el.findtext('notations/technical/string')
    if string:
        nd['string'] = int(string)
    fx = {}
    for key, path in [('accent', 'articulations/accent'), ('staccato', 'articulations/staccato'),
                      ('hammer', 'technical/hammer-on[@type="start"]'), ('trill', 'ornaments/trill-mark')]:
        if el.find('notations/' + path) is not None:
            fx[key] = True
    if el.find('notations/technical/harmonic') is not None:
        fx['harmonic'] = 'artificial' if el.find('notations/technical/harmonic/artificial') is not None else 'natural'
    bend = el.findtext('notations/technical/bend/bend-alter')
    if bend:
        fx['bend'] = {'type': 'bend', 'semitones': float(bend)}
    if el.find('notations/slide[@type="start"]') is not None:
        fx['slide'] = 'shift'
    if fx:
        nd['effect'] = fx
    return nd


def _read_musicxml(data, title):
    root = ET.fromstring(data)
    for el in root.iter():
        el.tag = el.tag.rsplit('}', 1)[-1]
    if root.tag == 'score-timewise':
        parts = {}
        for m in root.findall('measure'):
            for part in m.findall('part'):
                pid = part.get('id')
                if pid not in parts:
                    parts[pid] = _tag(root, 'part', id=pid)
                _tag(parts[pid], 'measure', number=m.get('number')).extend(list(part))
    elif root.tag != 'score-partwise':
        raise ValueError('Expected a MusicXML partwise or timewise score')
    title = root.findtext('work/work-title') or root.findtext('movement-title') or title
    artist = root.findtext('identification/creator[@type="composer"]', '')
    headers, tracks = [], []
    for part, tr, drums in _xml_tracks(root):
        division, transpose = 1, 0
        for mi, m in enumerate(part.findall('measure')):
            if mi == len(headers):
                headers.append({'number': mi+1, 'keySignature': headers[-1]['keySignature'] if mi else 'CMajor',
                                'timeSignature': headers[-1]['timeSignature'] if mi else {'num': 4, 'den': 4}})
            h = headers[mi]
            pos = last = 0
            events = []
            annotations = defaultdict(dict)
            for el in m:
                if el.tag == 'attributes':
                    division = int(el.findtext('divisions') or division)
                    if division <= 0:
                        raise ValueError('MusicXML divisions must be positive')
                    if el.find('time/beats') is not None:
                        num = sum(int(n) for n in el.findtext('time/beats').split('+'))
                        h['timeSignature'] = {'num': num, 'den': int(el.findtext('time/beat-type'))}
                    if el.find('key/fifths') is not None:
                        h['keySignature'] = FIFTHS_TO_KEY.get(int(el.findtext('key/fifths')), 'CMajor')
                    if el.find('transpose') is not None:
                        transpose = int(el.findtext('transpose/chromatic', '0')) + 12 * int(el.findtext('transpose/octave-change', '0'))
                elif el.tag == 'harmony':
                    chord = _read_harmony(el)
                    if chord:
                        annotations[pos]['chord'] = chord
                elif el.tag in ('sound', 'direction'):
                    sound = el if el.tag == 'sound' else el.find('sound')
                    bpm = sound.get('tempo') if sound is not None else None
                    bpm = bpm or el.findtext('direction-type/metronome/per-minute')
                    if bpm:
                        target = h if not pos else annotations[pos]
                        target['tempo'] = round(float(bpm))
                    marker = el.findtext('direction-type/rehearsal')
                    if marker:
                        h['marker'] = {'title': marker, 'color': TRACK_COLORS[0]}
                    text = el.findtext('direction-type/words')
                    if text:
                        annotations[pos]['text'] = text
                elif el.tag == 'barline':
                    rep = el.find('repeat')
                    if rep is not None:
                        if rep.get('direction') == 'forward':
                            h['repeatOpen'] = True
                        elif rep.get('direction') == 'backward':
                            h['repeatClose'] = max(2, int(rep.get('times', 2)))
                    ending = el.find('ending[@type="start"]')
                    if ending is not None:
                        numbers = {int(x) for x in re.findall(r'\d+', ending.get('number', ''))}
                        h['repeatAlternative'] = sum(1 << (n - 1) for n in numbers if 1 <= n <= 8)
                elif el.tag in ('backup', 'forward'):
                    pos += int(el.findtext('duration')) * (-1 if el.tag == 'backup' else 1)
                elif el.tag == 'note' and el.find('grace') is None:
                    ticks = int(el.findtext('duration', '0'))
                    if not ticks:
                        continue
                    if el.find('chord') is None:
                        last, pos = pos, pos + ticks
                    nd = _xml_note(el, drums, transpose)
                    value = next((v for v, name in _XML_TYPES.items() if el.findtext('type') == name), None)
                    dur = None
                    if value:
                        dots = len(el.findall('dot'))
                        dur = {'value': value, 'dotted': dots == 1}
                        if dots > 1:
                            dur['doubleDotted'] = True
                        ratio = el.find('time-modification')
                        if ratio is not None:
                            dur['tuplet'] = {'enters': int(ratio.findtext('actual-notes')),
                                             'times': int(ratio.findtext('normal-notes'))}
                        if abs(duration_to_quarters(dur) * division - ticks) > 0.51:
                            dur = None
                    lyrics = el.findtext('lyric/text')
                    if lyrics:
                        annotations[last]['lyrics'] = lyrics
                    events.append((last, last + ticks, nd, dur))
            length = max([pos] + [stop for _, stop, _, _ in events])
            beats = _timeline_beats(events, annotations, length, division) if length else []
            tr['measures'].append({'number': mi+1, 'beats': beats})
        tracks.append(tr)
    return _finish_import(headers, tracks, title, artist)


def _unpack_mxl(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        path = None
        if 'META-INF/container.xml' in archive.namelist():
            if archive.getinfo('META-INF/container.xml').file_size > 1024 * 1024:
                raise ValueError('Oversized MXL manifest')
            manifest = ET.fromstring(archive.read('META-INF/container.xml'))
            node = manifest.find('.//{*}rootfile')
            if node is not None:
                path = node.get('full-path')
        if not path:
            path = next((n for n in archive.namelist() if n.lower().endswith(('.xml', '.musicxml'))
                         and not n.startswith('META-INF/')), None)
        if not path or archive.getinfo(path).file_size > 64 * 1024 * 1024:
            raise ValueError('MXL lacks a score under 64 MiB')
        return archive.read(path)


def import_music_file(raw_bytes, filename):
    """Parse SMF, XML and compressed MXL directly from the upload buffer."""
    title, ext = os.path.splitext(os.path.basename(filename))
    try:
        if ext.lower() in ('.mid', '.midi'):
            return _read_midi(raw_bytes, title)
        if ext.lower() == '.mxl':
            raw_bytes = _unpack_mxl(raw_bytes)
        return _read_musicxml(raw_bytes, title)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f'Cannot read {ext} score: {exc}') from exc
