# -*- coding: utf-8 -*-
"""Canonical score data model, instrument presets, music theory & auto-fingering.

Everything in Bass Pro (GTP I/O, PDF converter, Jianpu converter, REST API,
and the React/SVG frontend) speaks this single JSON-serializable schema:

Score:
  id: str
  meta: {
    title, subtitle, artist, album, tab, copyright, instructions, comments,
    tempo (int BPM), keySignature (str e.g. 'CMajor'), timeSignature: {num, den},
    encoding ('gbk'|'cp1252'|'shift_jis'|'utf-8')
  }
  measures: [  # measure headers (global across tracks)
    {
      number: int (1-based),
      timeSignature?: {num, den},
      keySignature?: str,
      tempo?: int,
      tempoChanges?: [{position: float, bpm: int, linear: bool}],  # fraction of this measure
      keyMode?: 'major'|'minor',  # keySignature holds the matching major key's fifths
      marker?: {title: str, color?: str},
      repeatOpen?: bool,
      repeatClose?: int,   # 0 = none, 2 = play twice (total passes)
      repeatAlternative?: int, # bitmask for voltas (1 = '1.', 2 = '2.', etc.)
    }
  ]
  tracks: [
    {
      id: str,
      name: str,
      instrument: int (GM MIDI program 0-127),
      channel: int (0-15, 9 = drums),
      isPercussion: bool,
      clef: 'treble'|'bass'|'alto'|'tenor'|'percussion'|'treble_8vb',
      tuning: [int, ...] (MIDI pitches, highest string first; [] for non-fretted/drums),
      fretCount: int,
      capo: int,
      volume: int (0-127),
      pan: int (0-127),
      color: str,
      muted: bool,
      solo: bool,
      measures: [
        {
          number: int,
          beats: [
            {
              id: str,
              duration: {value: 1|2|4|8|16|32|64|128, dotted: bool, doubleDotted?: bool, tuplet?: {enters, times}},
              isRest: bool,
              chord?: str,
              text?: str,
              lyrics?: str,
              tempo?: int,
              graceNotes?: 'BeforeBeat'|'OnBeat',  # does not advance the measure clock
              effect?: {
                vibrato?: bool,
                palmMute?: bool,
                letRing?: bool,
                slap?: bool,
                pop?: bool,
                tapping?: bool,
                stroke?: 'up'|'down'|null,
              },
              notes: [
                {
                  string: int (1-based, 1 = highest string),
                  fret: int (0-30),
                  midi: int (MIDI note number 0-127),
                  velocity: int (1-127),
                  type: 'normal'|'tie'|'dead'|'ghost',
                  staff?: int, voice?: int,  # zero-based source indices
                  continuation?: bool,  # generated tie at a different voice's boundary
                  effect?: {
                    hammer?: bool,
                    slide?: 'shift'|'legato'|'inBelow'|'inAbove'|'outDown'|'outUp'|null,
                    bend?: {type: 'bend'|'release'|'prebend', semitones: float}|null,
                    harmonic?: 'natural'|'artificial'|'pinch'|'tap'|null,
                    vibrato?: bool,
                    palmMute?: bool,
                    letRing?: bool,
                    accent?: bool,
                    heavyAccent?: bool,
                    staccato?: bool,
                    trill?: bool,
                    ghost?: bool,
                    dead?: bool,
                  }
                }
              ]
            }
          ]
        }
      ]
    }
  ]
"""
import copy
import math
import re
import uuid
from fractions import Fraction
from collections import defaultdict
from functools import lru_cache

TRACK_COLORS = [
    '#38bdf8', '#f59e0b', '#f43f5e', '#10b981', '#a78bfa',
    '#fb923c', '#2dd4bf', '#e879f9', '#84cc16', '#60a5fa',
]

# Standard instrument / tuning presets (highest string first)
TUNING_PRESETS = {
    'bass_4_std': {
        'label': 'Bass 4-String Standard (G-D-A-E)',
        'tuning': [43, 38, 33, 28],
        'instrument': 33,
        'clef': 'bass',
        'trackName': 'Bass',
        'fretCount': 24,
        'color': '#38bdf8',
    },
    'bass_4_dropd': {
        'label': 'Bass 4-String Drop D (G-D-A-D)',
        'tuning': [43, 38, 33, 26],
        'instrument': 34,
        'clef': 'bass',
        'trackName': 'Bass (Drop D)',
        'fretCount': 24,
        'color': '#38bdf8',
    },
    'bass_4_eb': {
        'label': 'Bass 4-String Half-Step Down (Gb-Db-Ab-Eb)',
        'tuning': [42, 37, 32, 27],
        'instrument': 33,
        'clef': 'bass',
        'trackName': 'Bass (Eb)',
        'fretCount': 24,
        'color': '#38bdf8',
    },
    'bass_5_std': {
        'label': 'Bass 5-String Standard (G-D-A-E-B)',
        'tuning': [43, 38, 33, 28, 23],
        'instrument': 33,
        'clef': 'bass',
        'trackName': '5-String Bass',
        'fretCount': 24,
        'color': '#0ea5e9',
    },
    'bass_6_std': {
        'label': 'Bass 6-String Standard (C-G-D-A-E-B)',
        'tuning': [48, 43, 38, 33, 28, 23],
        'instrument': 35,
        'clef': 'bass',
        'trackName': '6-String Bass',
        'fretCount': 24,
        'color': '#0284c7',
    },
    'guitar_6_std': {
        'label': 'Guitar 6-String Standard (E-B-G-D-A-E)',
        'tuning': [64, 59, 55, 50, 45, 40],
        'instrument': 25,
        'clef': 'treble_8vb',
        'trackName': 'Guitar',
        'fretCount': 24,
        'color': '#f59e0b',
    },
    'guitar_6_dropd': {
        'label': 'Guitar 6-String Drop D (E-B-G-D-A-D)',
        'tuning': [64, 59, 55, 50, 45, 38],
        'instrument': 29,
        'clef': 'treble_8vb',
        'trackName': 'Guitar (Drop D)',
        'fretCount': 24,
        'color': '#f97316',
    },
    'guitar_6_eb': {
        'label': 'Guitar 6-String Half-Step Down (Eb)',
        'tuning': [63, 58, 54, 49, 44, 39],
        'instrument': 27,
        'clef': 'treble_8vb',
        'trackName': 'Guitar (Eb)',
        'fretCount': 24,
        'color': '#fb923c',
    },
    'guitar_6_openg': {
        'label': 'Guitar 6-String Open G (D-B-G-D-G-D)',
        'tuning': [62, 59, 55, 50, 43, 38],
        'instrument': 25,
        'clef': 'treble_8vb',
        'trackName': 'Guitar (Open G)',
        'fretCount': 24,
        'color': '#eab308',
    },
    'guitar_7_std': {
        'label': 'Guitar 7-String Standard (E-B-G-D-A-E-B)',
        'tuning': [64, 59, 55, 50, 45, 40, 35],
        'instrument': 30,
        'clef': 'treble_8vb',
        'trackName': '7-String Guitar',
        'fretCount': 24,
        'color': '#ef4444',
    },
    'guitar_8_std': {
        'label': 'Guitar 8-String Standard (E-B-G-D-A-E-B-F#)',
        'tuning': [64, 59, 55, 50, 45, 40, 35, 30],
        'instrument': 30,
        'clef': 'treble_8vb',
        'trackName': '8-String Guitar',
        'fretCount': 24,
        'color': '#dc2626',
    },
    'ukulele_4_std': {
        'label': 'Ukulele 4-String Standard (A-E-C-G)',
        'tuning': [69, 64, 60, 67],
        'instrument': 24,
        'clef': 'treble',
        'trackName': 'Ukulele',
        'fretCount': 18,
        'color': '#10b981',
    },
    'banjo_5_std': {
        'label': 'Banjo 5-String Open G (D-B-G-D-G)',
        'tuning': [62, 59, 55, 50, 67],
        'instrument': 105,
        'clef': 'treble',
        'trackName': 'Banjo',
        'fretCount': 22,
        'color': '#14b8a6',
    },
    'piano': {
        'label': 'Piano / Keyboard (Grand)',
        'tuning': [],
        'instrument': 0,
        'clef': 'treble',
        'trackName': 'Piano',
        'fretCount': 0,
        'color': '#a78bfa',
    },
    'drums': {
        'label': 'Drums / Percussion',
        'tuning': [],
        'instrument': 0,
        'clef': 'percussion',
        'trackName': 'Drums',
        'fretCount': 0,
        'color': '#f43f5e',
    },
}

# Key signatures mapped to fifths count (sharps > 0, flats < 0) and tonic pitch class (C=0..B=11)
KEY_SIGNATURES = {
    'CMajor':      {'fifths': 0,  'tonic': 0,  'label': 'C / Am',   'jianpu': 'C',  'mode': 'major'},
    'GMajor':      {'fifths': 1,  'tonic': 7,  'label': 'G / Em',   'jianpu': 'G',  'mode': 'major'},
    'DMajor':      {'fifths': 2,  'tonic': 2,  'label': 'D / Bm',   'jianpu': 'D',  'mode': 'major'},
    'AMajor':      {'fifths': 3,  'tonic': 9,  'label': 'A / F#m',  'jianpu': 'A',  'mode': 'major'},
    'EMajor':      {'fifths': 4,  'tonic': 4,  'label': 'E / C#m',  'jianpu': 'E',  'mode': 'major'},
    'BMajor':      {'fifths': 5,  'tonic': 11, 'label': 'B / G#m',  'jianpu': 'B',  'mode': 'major'},
    'FMajorSharp': {'fifths': 6,  'tonic': 6,  'label': 'F# / D#m', 'jianpu': 'F#', 'mode': 'major'},
    'CMajorSharp': {'fifths': 7,  'tonic': 1,  'label': 'C# / A#m', 'jianpu': 'C#', 'mode': 'major'},
    'FMajor':      {'fifths': -1, 'tonic': 5,  'label': 'F / Dm',   'jianpu': 'F',  'mode': 'major'},
    'BMajorFlat':  {'fifths': -2, 'tonic': 10, 'label': 'Bb / Gm',  'jianpu': 'Bb', 'mode': 'major'},
    'EMajorFlat':  {'fifths': -3, 'tonic': 3,  'label': 'Eb / Cm',  'jianpu': 'Eb', 'mode': 'major'},
    'AMajorFlat':  {'fifths': -4, 'tonic': 8,  'label': 'Ab / Fm',  'jianpu': 'Ab', 'mode': 'major'},
    'DMajorFlat':  {'fifths': -5, 'tonic': 1,  'label': 'Db / Bbm', 'jianpu': 'Db', 'mode': 'major'},
    'GMajorFlat':  {'fifths': -6, 'tonic': 6,  'label': 'Gb / Ebm', 'jianpu': 'Gb', 'mode': 'major'},
    'CMajorFlat':  {'fifths': -7, 'tonic': 11, 'label': 'Cb / Abm', 'jianpu': 'Cb', 'mode': 'major'},
}

FIFTHS_TO_KEY = {v['fifths']: k for k, v in KEY_SIGNATURES.items()}
JIANPU_KEY_TO_NAME = {v['jianpu']: k for k, v in KEY_SIGNATURES.items()}
# Add minor / alias mappings
JIANPU_KEY_TO_NAME.update({
    'C': 'CMajor', 'G': 'GMajor', 'D': 'DMajor', 'A': 'AMajor',
    'E': 'EMajor', 'B': 'BMajor', 'F#': 'FMajorSharp', 'Gb': 'GMajorFlat',
    'F': 'FMajor', 'Bb': 'BMajorFlat', 'Eb': 'EMajorFlat', 'Ab': 'AMajorFlat',
    'Db': 'DMajorFlat', 'C#': 'CMajorSharp', 'Cb': 'CMajorFlat',
    'Am': 'CMajor', 'Em': 'GMajor', 'Bm': 'DMajor', 'F#m': 'AMajor',
    'C#m': 'EMajor', 'G#m': 'BMajor', 'Dm': 'FMajor', 'Gm': 'BMajorFlat',
    'Cm': 'EMajorFlat', 'Fm': 'AMajorFlat', 'Bbm': 'DMajorFlat', 'Ebm': 'GMajorFlat',
})

NOTE_NAMES_SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
NOTE_NAMES_FLAT  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']

# Valid standard durations in quarter-note beats
STANDARD_DURATIONS = [
    (4.0,  1, False, None),
    (3.0,  2, True,  None),
    (2.0,  2, False, None),
    (1.5,  4, True,  None),
    (1.0,  4, False, None),
    (0.75, 8, True,  None),
    (0.5,  8, False, None),
    (0.375, 16, True, None),
    (0.25, 16, False, None),
    (0.1875, 32, True, None),
    (0.125, 32, False, None),
    (0.0625, 64, False, None),
    # Triplets (enters=3, times=2)
    (4.0/3.0,  2, False, {'enters': 3, 'times': 2}),
    (2.0/3.0,  4, False, {'enters': 3, 'times': 2}),
    (1.0/3.0,  8, False, {'enters': 3, 'times': 2}),
    (1.0/6.0, 16, False, {'enters': 3, 'times': 2}),
    (1.0/12.0, 32, False, {'enters': 3, 'times': 2}),
]


def new_id(prefix='id'):
    return f'{prefix}_{uuid.uuid4().hex}'


def midi_to_note_name(midi, prefer_flat=False):
    names = NOTE_NAMES_FLAT if prefer_flat else NOTE_NAMES_SHARP
    octave = (midi // 12) - 1
    return f'{names[midi % 12]}{octave}'


def duration_to_quarters(dur):
    """Convert duration dict to float quarter-note beats."""
    value = int(dur.get('value', 4))
    if value <= 0:
        raise ValueError('Note value must be positive')
    base = 4.0 / value
    if dur.get('doubleDotted'):
        base *= 1.75
    elif dur.get('dotted'):
        base *= 1.5
    tup = dur.get('tuplet')
    if tup and tup.get('enters') and tup.get('times'):
        base *= float(tup['times']) / float(tup['enters'])
    return base


def quarters_to_duration(q):
    """Snap a float quarter-note duration to the nearest canonical duration dict."""
    if q <= 0 or not math.isfinite(q):
        raise ValueError('Duration must be positive and finite')
    best = min(STANDARD_DURATIONS, key=lambda x: abs(x[0] - q))
    d = {'value': best[1], 'dotted': best[2]}
    if best[3]:
        d['tuplet'] = dict(best[3])
    return d


def split_duration(quarters):
    """Spell a long/irregular interval as tied standard values on a 1/192 grid.

    Prefer one dotted value or one tuplet when possible. Avoid inserting
    triplets just to make a binary rhythm slightly shorter.
    """
    if not 0 < quarters <= 256:
        raise ValueError('Expected a duration between 0 and 256 quarters')
    q = Fraction(float(quarters)).limit_denominator(192)
    options = [(Fraction(6), 1, True, None)] + [
        (Fraction(x).limit_denominator(192), v, d, t)
        for x, v, d, t in STANDARD_DURATIONS
    ] + [(Fraction(3, 32), 64, True, None), (Fraction(1, 32), 128, False, None),
         (Fraction(1, 24), 64, False, {'enters': 3, 'times': 2}),
         (Fraction(1, 48), 128, False, {'enters': 3, 'times': 2})]
    options.sort(key=lambda x: -x[0])
    while q > 0:
        binary = q.denominator & (q.denominator - 1) == 0
        exact_grid = (q * 48).denominator == 1
        val = next((x for x in options if x[0] <= q and (not binary or not x[3])
                    and (not exact_grid or (x[0] * 48).denominator == 1)
                    and (q == x[0] or q - x[0] >= Fraction(1, 48))), None)
        if val is None:
            if q >= Fraction(1, 48):
                yield quarters_to_duration(float(q))
            return
        length, value, dot, tup = val
        yield {'value': value, 'dotted': dot, **({'tuplet': dict(tup)} if tup else {})}
        q -= length


def rest_beats(ts):
    """Create rests for one full measure, including meters longer than 4/4."""
    return [{'id': new_id('b'), 'duration': d, 'notes': [], 'isRest': True}
            for d in split_duration(meter_quarters(ts))]


@lru_cache(maxsize=256)
def _split_voice_interval(length):
    return tuple(split_duration(length))


def combine_voices(voices, meter, *, fretted):
    """Merge parallel staves/voices by onset. Preserve source notes and mark only
    generated fragments of sustained notes as continuations. Grace notes occupy
    the next onset without stealing time from subsequent bars.
    """
    active = [v for v in voices if any(b['notes'] or b.get('lyrics') or b.get('text')
                                      or b.get('chord') or b.get('tempo') for b in v)]
    if len(active) < 2:
        return next(iter(active), None) or next((v for v in voices if v), None) or rest_beats(meter)
    events, graces = defaultdict(list), defaultdict(list)
    for voice in active:
        tick = Fraction(0)
        for beat in voice:
            if beat.get('graceNotes'):
                graces[tick].append(beat)
                continue
            length = Fraction(duration_to_quarters(beat['duration'])).limit_denominator(4096)
            events[tick].append((beat, tick + length))
            tick += length
        events[tick]

    points = sorted(events)
    beats, held = [], []
    for start, end in zip(points, points[1:]):
        beats.extend(graces[start])
        held = [(n, stop) for n, stop in held if stop > start]
        extra = {}
        for beat, stop in events[start]:
            held.extend((n, stop) for n in beat['notes'])
            for field in ('text', 'chord', 'lyrics'):
                if beat.get(field) and beat[field] != extra.get(field):
                    extra[field] = (extra[field] + ' / ' if field in extra else '') + beat[field]
            if beat.get('tempo'):
                extra['tempo'] = beat['tempo']
            if beat.get('effect'):
                extra.setdefault('effect', {}).update(beat['effect'])
        # Reuse the original spelling (including tuplets) whenever possible.
        exact = next((b['duration'] for b, stop in events[start] if stop == end), None)
        durations = [exact] if exact else _split_voice_interval(end - start)
        if not durations:
            raise ValueError('Simultaneous rhythmic subdivision is too small to represent')
        for dur in durations:
            notes = [n for n, _ in held]
            if not fretted:
                # Keys and drum hits use synthetic lanes for editing. The
                # original staff and voice remain on each note for tie identity.
                for lane, note in enumerate(notes, 1):
                    note['string'] = lane
            beats.append({'id': new_id('b'), 'duration': dict(dur), 'notes': notes, 'isRest': not notes, **extra})
            extra = {}
            held = [({**n, 'type': 'tie', 'continuation': True}, stop) for n, stop in held]
    beats.extend(graces[points[-1]])
    return beats or rest_beats(meter)


def meter_quarters(ts):
    if not ts:
        return 4.0
    num, den = int(ts.get('num', 4)), int(ts.get('den', 4))
    if num < 1 or den < 1:
        raise ValueError('Invalid meter')
    return num * 4.0 / den


def default_tuning_for_strings(n):
    return {
        4: [43, 38, 33, 28],
        5: [43, 38, 33, 28, 23],
        6: [64, 59, 55, 50, 45, 40],
        7: [64, 59, 55, 50, 45, 40, 35],
        8: [64, 59, 55, 50, 45, 40, 35, 30],
    }.get(n, [43, 38, 33, 28])


def default_clef_for_tuning(tuning, is_percussion=False):
    if is_percussion:
        return 'percussion'
    if not tuning:
        return 'treble'
    avg = sum(tuning) / len(tuning)
    if avg < 44:
        return 'bass'
    if len(tuning) >= 6 and min(tuning) < 46:
        return 'treble_8vb'
    return 'treble'


def auto_fingering_sequence(pitches_per_beat, tuning, fret_count=24, preferred_pos=None, fixed=None):
    """Assign optimal (string_1based, fret) for each note in each beat using DP.

    pitches_per_beat: list of lists of MIDI pitches (e.g. [[40], [43, 47], [], [45]])
    tuning: list of open string MIDI pitches, highest string first
    Returns: list of lists of (string_1based, fret) tuples matching input structure.
    """
    if not tuning:
        return [[(i + 1, midi) for i, midi in enumerate(chord)] for chord in pitches_per_beat]

    n_strings = len(tuning)

    def candidates_for_pitch(midi):
        cands = []
        for si, open_m in enumerate(tuning):
            fret = midi - open_m
            if 0 <= fret <= fret_count:
                cands.append((si + 1, fret))
        if not cands:
            # Clamp into playable range by octave shift
            shifted = midi
            min_m = min(tuning)
            max_m = max(tuning) + fret_count
            if shifted < min_m:
                shifted += 12 * math.ceil((min_m - shifted) / 12)
            if shifted > max_m:
                shifted -= 12 * math.ceil((shifted - max_m) / 12)
            for si, open_m in enumerate(tuning):
                fret = shifted - open_m
                if 0 <= fret <= fret_count:
                    cands.append((si + 1, fret))
        return cands or [(n_strings, 0)]

    def chord_assigns(pitches, locked):
        """Enumerate valid non-overlapping string assignments for a chord."""
        if not pitches:
            return [[]]
        if len(pitches) > 128:
            raise ValueError('A chord has more than 128 notes')
        cands_list = [[locked[i]] if i in locked else candidates_for_pitch(m)
                      for i, m in enumerate(pitches)]
        # Resolve the most constrained pitches first. This matters for low
        # notes and for re-entrant ukulele/banjo tunings.
        order = sorted(range(len(pitches)), key=lambda i: (len(cands_list[i]), pitches[i]))
        results = []
        current = [None] * len(pitches)

        def backtrack(idx, used_strings, lo, hi, span):
            if len(results) >= 48:
                return
            if idx == len(pitches):
                results.append(list(current))
                return
            i = order[idx]
            for s, f in cands_list[i]:
                if s in used_strings:
                    continue
                low, high = (min(lo, f), max(hi, f)) if f else (lo, hi)
                if high - low <= span:
                    current[i] = (s, f)
                    backtrack(idx + 1, used_strings | {s}, low, high, span)

        if len(pitches) <= n_strings:
            backtrack(0, set(), math.inf, 0, 5)
            if not results:
                backtrack(0, set(), math.inf, 0, fret_count)
        if not results:
            # Fallback: allow unconstrained best per pitch
            fallback = []
            used = set()
            for cl in cands_list:
                free = [c for c in cl if c[0] not in used]
                pick = min(free or cl, key=lambda x: x[1] + (0 if x[1] <= 12 else 5))
                used.add(pick[0])
                fallback.append(pick)
            results = [fallback]
        return results

    def chord_cost(assign):
        if not assign:
            return 0.0
        frets = [f for _, f in assign]
        fretted = [f for f in frets if f > 0]
        cost = 0.0
        # Slight preference for lower register (frets 0..7) unless preferred_pos given
        for _, f in assign:
            if f == 0:
                cost += 0.2
            elif preferred_pos is not None:
                cost += abs(f - preferred_pos) * 0.4
            else:
                cost += f * 0.35 + (max(0, f - 12) * 1.2)
        if len(fretted) > 1:
            span = max(fretted) - min(fretted)
            cost += span * 0.8
        return cost

    def hand_center(assign):
        fretted = [f for _, f in assign if f > 0]
        return (sum(fretted) / len(fretted)) if fretted else None

    # Viterbi DP across beats
    dp = []
    options_all = [chord_assigns(p, fixed[i] if fixed else {}) for i, p in enumerate(pitches_per_beat)]
    for bi, opts in enumerate(options_all):
        layer = []
        for oi, opt in enumerate(opts):
            base = chord_cost(opt)
            if bi == 0:
                layer.append((base, -1))
            else:
                best_c, best_prev = math.inf, 0
                hc_cur = hand_center(opt)
                for pi, (prev_c, _) in enumerate(dp[bi - 1]):
                    hc_prev = hand_center(options_all[bi - 1][pi])
                    trans = 0.0
                    if hc_cur is not None and hc_prev is not None:
                        diff = abs(hc_cur - hc_prev)
                        trans = diff * 0.65 + (max(0.0, diff - 4.0) * 1.4)
                    # Penalize unnecessary string jumps on single-note melodies
                    if len(opt) == 1 and len(options_all[bi - 1][pi]) == 1:
                        if opt[0][0] != options_all[bi - 1][pi][0][0]:
                            trans += 0.25
                    total = prev_c + base + trans
                    if total < best_c:
                        best_c = total
                        best_prev = pi
                layer.append((best_c, best_prev))
        dp.append(layer)

    if not dp:
        return []
    # Backtrack
    last_idx = min(range(len(dp[-1])), key=lambda i: dp[-1][i][0])
    chosen = []
    cur_idx = last_idx
    for bi in range(len(dp) - 1, -1, -1):
        chosen.append(options_all[bi][cur_idx])
        cur_idx = dp[bi][cur_idx][1]
    chosen.reverse()
    return chosen


def refinger_track(track, new_tuning=None):
    """Re-assign TAB string/fret for an entire track based on MIDI pitches."""
    tuning = new_tuning if new_tuning is not None else track.get('tuning', [])
    track = copy.deepcopy(track)
    if not tuning or track.get('isPercussion'):
        return track
    track['tuning'] = list(tuning)
    track['clef'] = default_clef_for_tuning(tuning, track.get('isPercussion', False))
    fret_count = track.get('fretCount') or 24
    track['fretCount'] = fret_count
    sounding = [pitch + int(track.get('capo', 0)) for pitch in tuning]

    # Collect flat beats that have notes
    flat_refs = []
    pitches_seq = []
    for m in track['measures']:
        for b in m['beats']:
            if b.get('isRest') or not b.get('notes'):
                continue
            flat_refs.append(b['notes'])
            pitches_seq.append([n['midi'] for n in b['notes']])

    assigned = auto_fingering_sequence(pitches_seq, sounding, fret_count=fret_count)
    # Keep tied notes glued to the same string/fret as the preceding note of same pitch
    last_pos_by_midi = {}
    for notes, assigns in zip(flat_refs, assigned):
        locked = {i: last_pos_by_midi[n['midi']] for i, n in enumerate(notes)
                  if n.get('type') == 'tie' and n['midi'] in last_pos_by_midi}
        if locked:
            assigns = auto_fingering_sequence([[n['midi'] for n in notes]], sounding, fret_count,
                                              fixed=[locked])[0]
        for n, (s, f) in zip(notes, assigns):
            n['string'], n['fret'] = s, f
            last_pos_by_midi[n['midi']] = (s, f)
            n.pop('unplayable', None)
            if sounding[s - 1] + f != n['midi'] or sum(ss == s for ss, _ in assigns) > 1:
                n['unplayable'] = True
    return track


def transpose_score(score, semitones, new_key=None):
    """Transpose all pitched tracks and preserve modulation between bars."""
    score = copy.deepcopy(score)
    original = score['meta'].get('keySignature', 'CMajor')
    semitones = int(semitones)
    new_key = JIANPU_KEY_TO_NAME.get(new_key, new_key)
    if new_key and new_key not in KEY_SIGNATURES:
        raise ValueError('Unknown key signature')

    def shifted(key):
        if new_key and key == original:
            return new_key
        if semitones % 12 == 0:
            return key
        info = KEY_SIGNATURES.get(key, KEY_SIGNATURES['CMajor'])
        target = (info['tonic'] + semitones) % 12
        return min((k for k, v in KEY_SIGNATURES.items() if v['tonic'] == target),
                   key=lambda k: abs(KEY_SIGNATURES[k]['fifths']))

    score['meta']['keySignature'] = shifted(original)
    for mh in score['measures']:
        if mh.get('keySignature'):
            mh['keySignature'] = shifted(mh['keySignature'])
    if not semitones:
        return score

    def transpose_symbol(match):
        root = match[2].replace('♯', '#').replace('♭', 'b')
        pitch = NOTE_NAMES_SHARP.index(root[0])
        pitch += int(root.endswith('#')) - int(root.endswith('b'))
        return match[1] + names[(pitch + semitones) % 12]

    for i, tr in enumerate(score['tracks']):
        if tr.get('isPercussion'):
            continue
        tuning = tr.get('tuning', [])
        capo = int(tr.get('capo', 0))
        needs_refinger = False
        key = score['meta']['keySignature']
        for mi, m in enumerate(tr['measures']):
            if mi < len(score['measures']):
                key = score['measures'][mi].get('keySignature') or key
            names = NOTE_NAMES_FLAT if KEY_SIGNATURES.get(key, {}).get('fifths', 0) < 0 else NOTE_NAMES_SHARP
            for b in m['beats']:
                if b.get('chord'):
                    b['chord'] = re.sub(r'(^|/)([A-G][#b♯♭]?)', transpose_symbol, b['chord'])
                for n in b.get('notes', []):
                    n['midi'] = max(0, min(127, n['midi'] + semitones))
                    if tuning:
                        idx = n.get('string', 1) - 1
                        fret = n['midi'] - tuning[idx] - capo if 0 <= idx < len(tuning) else -1
                        if 0 <= fret <= tr.get('fretCount', 24):
                            n['fret'] = fret
                            n.pop('unplayable', None)
                        else:
                            needs_refinger = True
                    else:
                        n['fret'] = n['midi']
        if needs_refinger:
            score['tracks'][i] = refinger_track(tr, tuning)
    return score


def create_empty_score(title='Untitled', preset_key='bass_4_std', bars=4,
                       tempo=120, time_sig=(4, 4), key_sig='CMajor'):
    preset = TUNING_PRESETS.get(preset_key, TUNING_PRESETS['bass_4_std'])
    num, den = map(int, time_sig)
    if not 1 <= bars <= 10000 or not 1 <= num <= 64 or den not in (1, 2, 4, 8, 16, 32, 64):
        raise ValueError('Invalid bar count or time signature')
    if not 1 <= int(tempo) <= 1000:
        raise ValueError('Invalid tempo')
    key_sig = JIANPU_KEY_TO_NAME.get(key_sig, key_sig)
    if key_sig not in KEY_SIGNATURES:
        raise ValueError('Unknown key signature')
    measure_headers = [
        {'number': i + 1, 'timeSignature': {'num': num, 'den': den}, 'keySignature': key_sig}
        for i in range(bars)
    ]
    measure_headers[0]['marker'] = {'title': 'Intro', 'color': '#38bdf8'}
    tr_measures = []
    for i in range(bars):
        beats = [
            {
                'id': new_id('b'),
                'duration': {'value': den, 'dotted': False},
                'isRest': True,
                'notes': [],
            }
            for _ in range(num)
        ]
        tr_measures.append({'number': i + 1, 'beats': beats})

    return {
        'id': new_id('score'),
        'meta': {
            'title': title,
            'subtitle': '',
            'artist': '',
            'album': '',
            'tab': 'Bass Pro',
            'copyright': '',
            'instructions': '',
            'comments': '',
            'tempo': int(tempo),
            'keySignature': key_sig,
            'timeSignature': {'num': num, 'den': den},
            'encoding': 'gbk',
        },
        'measures': measure_headers,
        'tracks': [
            {
                'id': new_id('tr'),
                'name': preset['trackName'],
                'instrument': preset['instrument'],
                'channel': 9 if preset_key == 'drums' else 0,
                'isPercussion': preset_key == 'drums',
                'clef': preset['clef'],
                'tuning': list(preset['tuning']),
                'fretCount': preset['fretCount'],
                'capo': 0,
                'volume': 100,
                'pan': 64,
                'color': preset['color'],
                'muted': False,
                'solo': False,
                'measures': tr_measures,
            }
        ],
    }


def create_demo_score():
    """Create a rich multi-track Bass Pro demo song (Bass + Guitar + Drums)."""
    def note(tuning, s, f, ntype='normal', vel=96, effect=None):
        midi = tuning[s - 1] + f
        d = {'string': s, 'fret': f, 'midi': midi, 'velocity': vel, 'type': ntype}
        if effect:
            d['effect'] = effect
        return d

    def beat(val, notes, dotted=False, chord=None, text=None, lyrics=None, effect=None):
        b = {
            'id': new_id('b'),
            'duration': {'value': val, 'dotted': dotted},
            'isRest': len(notes) == 0,
            'notes': notes,
        }
        if chord:
            b['chord'] = chord
        if text:
            b['text'] = text
        if lyrics:
            b['lyrics'] = lyrics
        if effect:
            b['effect'] = effect
        return b

    bass_t = [43, 38, 33, 28]
    gtr_t = [64, 59, 55, 50, 45, 40]

    bass_measures = [
        # Bar 1: G major groovy bassline
        {'number': 1, 'beats': [
            beat(8, [note(bass_t, 4, 3)], chord='G', text='Slap'),
            beat(8, [note(bass_t, 4, 3, 'dead')]),
            beat(8, [note(bass_t, 3, 2)]),
            beat(8, [note(bass_t, 3, 5, effect={'hammer': True})]),
            beat(4, [note(bass_t, 2, 5, effect={'vibrato': True})]),
            beat(8, [note(bass_t, 2, 2)]),
            beat(8, [note(bass_t, 3, 5)]),
        ]},
        # Bar 2: Em7 walking groove
        {'number': 2, 'beats': [
            beat(8, [note(bass_t, 4, 0)], chord='Em7'),
            beat(8, [note(bass_t, 4, 0)]),
            beat(8, [note(bass_t, 3, 2)]),
            beat(8, [note(bass_t, 4, 3)]),
            beat(8, [note(bass_t, 3, 2, effect={'slide': 'legato'})]),
            beat(8, [note(bass_t, 3, 5)]),
            beat(4, [note(bass_t, 2, 2)]),
        ]},
        # Bar 3: Cmaj7 syncopated
        {'number': 3, 'beats': [
            beat(4, [note(bass_t, 3, 3)], dotted=True, chord='Cmaj7'),
            beat(8, [note(bass_t, 2, 2)]),
            beat(8, [note(bass_t, 2, 5)]),
            beat(8, [note(bass_t, 1, 4)]),
            beat(8, [note(bass_t, 2, 5)]),
            beat(8, [note(bass_t, 3, 3)]),
        ]},
        # Bar 4: D7 turnaround
        {'number': 4, 'beats': [
            beat(8, [note(bass_t, 3, 5)], chord='D7'),
            beat(8, [note(bass_t, 3, 5)]),
            beat(8, [note(bass_t, 2, 4)]),
            beat(8, [note(bass_t, 1, 5)]),
            beat(8, [note(bass_t, 1, 4)]),
            beat(8, [note(bass_t, 1, 2)]),
            beat(8, [note(bass_t, 2, 5)]),
            beat(8, [note(bass_t, 2, 0)]),
        ]},
    ]

    gtr_measures = [
        {'number': 1, 'beats': [
            beat(4, [note(gtr_t, 6, 3), note(gtr_t, 5, 2), note(gtr_t, 4, 0), note(gtr_t, 3, 0), note(gtr_t, 2, 0), note(gtr_t, 1, 3)], chord='G'),
            beat(8, []),
            beat(8, [note(gtr_t, 3, 0), note(gtr_t, 2, 0), note(gtr_t, 1, 3)]),
            beat(4, [note(gtr_t, 4, 0), note(gtr_t, 3, 0), note(gtr_t, 2, 3)]),
            beat(4, [note(gtr_t, 4, 0), note(gtr_t, 3, 0), note(gtr_t, 2, 0)]),
        ]},
        {'number': 2, 'beats': [
            beat(4, [note(gtr_t, 6, 0), note(gtr_t, 5, 2), note(gtr_t, 4, 0), note(gtr_t, 3, 0), note(gtr_t, 2, 3), note(gtr_t, 1, 0)], chord='Em7'),
            beat(8, []),
            beat(8, [note(gtr_t, 3, 0), note(gtr_t, 2, 3), note(gtr_t, 1, 0)]),
            beat(2, [note(gtr_t, 4, 2), note(gtr_t, 3, 0), note(gtr_t, 2, 3)]),
        ]},
        {'number': 3, 'beats': [
            beat(4, [note(gtr_t, 5, 3), note(gtr_t, 4, 2), note(gtr_t, 3, 0), note(gtr_t, 2, 0), note(gtr_t, 1, 0)], dotted=True, chord='Cmaj7'),
            beat(8, [note(gtr_t, 3, 0), note(gtr_t, 2, 0), note(gtr_t, 1, 0)]),
            beat(2, [note(gtr_t, 4, 2), note(gtr_t, 3, 0), note(gtr_t, 2, 0)]),
        ]},
        {'number': 4, 'beats': [
            beat(4, [note(gtr_t, 4, 0), note(gtr_t, 3, 2), note(gtr_t, 2, 1), note(gtr_t, 1, 2)], chord='D7'),
            beat(4, [note(gtr_t, 3, 2), note(gtr_t, 2, 1), note(gtr_t, 1, 2)]),
            beat(4, [note(gtr_t, 4, 0), note(gtr_t, 3, 2), note(gtr_t, 2, 3), note(gtr_t, 1, 2)]),
            beat(4, [note(gtr_t, 3, 2), note(gtr_t, 2, 1), note(gtr_t, 1, 2)]),
        ]},
    ]

    def drum_n(midi, vel=96):
        return {'string': 1, 'fret': midi, 'midi': midi, 'velocity': vel, 'type': 'normal'}

    drum_bar = [
        beat(8, [drum_n(36, 110), drum_n(42, 85)]),
        beat(8, [drum_n(42, 65)]),
        beat(8, [drum_n(38, 105), drum_n(42, 85)]),
        beat(8, [drum_n(42, 65)]),
        beat(8, [drum_n(36, 100), drum_n(42, 85)]),
        beat(8, [drum_n(36, 90), drum_n(42, 65)]),
        beat(8, [drum_n(38, 105), drum_n(42, 85)]),
        beat(8, [drum_n(46, 90)]),
    ]
    drum_measures = [{'number': i + 1, 'beats': copy.deepcopy(drum_bar)} for i in range(4)]

    for measure in drum_measures:
        for drum_beat in measure['beats']:
            drum_beat['id'] = new_id('b')
            for index, drum_note in enumerate(drum_beat['notes']):
                drum_note['string'] = index + 1

    headers = [
        {'number': 1, 'timeSignature': {'num': 4, 'den': 4}, 'keySignature': 'GMajor',
         'marker': {'title': 'Groove A', 'color': '#38bdf8'}, 'repeatOpen': True},
        {'number': 2, 'timeSignature': {'num': 4, 'den': 4}, 'keySignature': 'GMajor'},
        {'number': 3, 'timeSignature': {'num': 4, 'den': 4}, 'keySignature': 'GMajor'},
        {'number': 4, 'timeSignature': {'num': 4, 'den': 4}, 'keySignature': 'GMajor', 'repeatClose': 2},
    ]

    return {
        'id': new_id('score'),
        'meta': {
            'title': 'Midnight Groove',
            'subtitle': 'Bass Pro Demo Session',
            'artist': 'Bass Pro Studio',
            'album': 'Starter Kit',
            'tab': 'Bass Pro',
            'copyright': '',
            'instructions': '',
            'comments': '试试切换顶部视图：「五线谱 + TAB」、「简谱」、「五线谱与简谱对照」，并按空格键播放！',
            'tempo': 96,
            'keySignature': 'GMajor',
            'timeSignature': {'num': 4, 'den': 4},
            'encoding': 'gbk',
        },
        'measures': headers,
        'tracks': [
            {
                'id': new_id('tr'),
                'name': 'Electric Bass',
                'instrument': 33,
                'channel': 0,
                'isPercussion': False,
                'clef': 'bass',
                'tuning': bass_t,
                'fretCount': 24,
                'capo': 0,
                'volume': 108,
                'pan': 64,
                'color': '#38bdf8',
                'muted': False,
                'solo': False,
                'measures': bass_measures,
            },
            {
                'id': new_id('tr'),
                'name': 'Clean Guitar',
                'instrument': 27,
                'channel': 1,
                'isPercussion': False,
                'clef': 'treble_8vb',
                'tuning': gtr_t,
                'fretCount': 24,
                'capo': 0,
                'volume': 88,
                'pan': 48,
                'color': '#f59e0b',
                'muted': False,
                'solo': False,
                'measures': gtr_measures,
            },
            {
                'id': new_id('tr'),
                'name': 'Drum Kit',
                'instrument': 0,
                'channel': 9,
                'isPercussion': True,
                'clef': 'percussion',
                'tuning': [],
                'fretCount': 0,
                'capo': 0,
                'volume': 92,
                'pan': 64,
                'color': '#f43f5e',
                'muted': False,
                'solo': False,
                'measures': drum_measures,
            },
        ],
    }
