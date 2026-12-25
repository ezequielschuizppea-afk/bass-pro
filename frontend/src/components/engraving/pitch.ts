import type { Note, Track } from '../../types/score'
import { jianpu, pitchName } from '../../utils/music'

// Staff coordinates are relative to the top line. A staff space is 10 units.
const naturals = [0, 2, 4, 5, 7, 9, 11]
const letters = 'CDEFGAB'
const majors = ['Cb', 'Gb', 'Db', 'Ab', 'Eb', 'Bb', 'F', 'C', 'G', 'D', 'A', 'E', 'B', 'F#', 'C#']
const minors = ['Ab', 'Eb', 'Bb', 'F', 'C', 'G', 'D', 'A', 'E', 'B', 'F#', 'C#', 'G#', 'D#', 'A#']
export const sharpSteps = [0, 3, -1, 2, 5, 1, 4]
export const flatSteps = [4, 1, 5, 2, 6, 3, 7]
const mod = (n: number, d: number) => (n % d + d) % d

export function keyInfo(name: string) {
  const root = name.replace(/Major|Minor|m$/g, '').replace(/Sharp|♯/, '#').replace(/Flat|♭/, 'b')
  const index = (/Minor|m$/.test(name) ? minors : majors).indexOf(root)
  const fifths = index < 0 ? 0 : index - 7
  const altered = (fifths < 0 ? 'BEADGCF' : 'FCGDAEB').slice(0, Math.abs(fifths))
  const alterations = [...letters].map(l => altered.includes(l) ? Math.sign(fifths) : 0)
  const tonic = majors[fifths + 7]
  const canonical = tonic[0] + 'Major' + (tonic[1] === 'b' ? 'Flat' : tonic[1] === '#' ? 'Sharp' : '')
  return { fifths, alterations, tonic: tonic.replace('#', '♯').replace('b', '♭'), canonical }
}

export type Key = ReturnType<typeof keyInfo>
export function staffInfo(track: Track) {
  const clef = track.isPercussion ? 'percussion' : track.clef
  // Concert MIDI pitches of fretted bass and guitar sound one octave below the written note.
  const bass8 = clef === 'bass' && track.instrument >= 32 && track.instrument <= 39
  const top = clef === 'bass' ? (bass8 ? 26 : 33) : clef === 'alto' ? 39 :
    clef === 'tenor' ? 37 : clef === 'treble_8vb' ? 38 : 45
  const keyShift = clef === 'bass' ? 2 : clef === 'alto' ? 1 : clef === 'tenor' ? -1 : 0
  const pitchLanes = !track.tuning.length && !track.isPercussion
  const lanes = pitchLanes ? track.measures.reduce((n, m) =>
    m.beats.reduce((max, beat) => Math.max(max, beat.notes.length), n), 3) : 0
  const labels = track.isPercussion ? ['CY', 'HH', 'SD', 'TM', 'BD'] : pitchLanes ?
    Array.from({ length: lanes }, () => '') : track.tuning.map(t => pitchName(t).replace(/-?\d+$/, ''))
  return { clef, top, keyShift, octave: bass8 || clef === 'treble_8vb',
    labels, pitchLanes, base: track.jianpuBaseOctave }
}

export type Staff = ReturnType<typeof staffInfo>
export function inputMidi(y: number, staff: Staff, key: Key) {
  const index = staff.top - Math.round(y / 5)
  const step = mod(index, 7)
  return Math.min(127, Math.max(0, Math.floor(index / 7) * 12 + naturals[step] + key.alterations[step]))
}

// General MIDI kit, including >one articulation per instrument family.
const drums: Record<number, [number, number, string]> = {
  35: [40, 5, 'K'], 36: [35, 5, 'K'], 37: [15, 3, 'R'], 38: [15, 3, 'S'],
  39: [20, 3, 'Cl'], 40: [15, 3, 'S'], 41: [30, 4, 'L'], 42: [-5, 2, 'x'],
  43: [25, 4, 'L'], 44: [45, 2, 'P'], 45: [20, 4, 'M'], 46: [-5, 2, 'o'],
  47: [10, 4, 'M'], 48: [5, 4, 'H'], 49: [-10, 1, 'C'], 50: [0, 4, 'H'],
  51: [0, 1, 'R'], 52: [-10, 1, 'Ch'], 53: [0, 1, 'B'], 55: [-5, 1, 'Sp'],
  57: [-10, 1, 'C'], 59: [0, 1, 'R'],
}

export type Accidental = -1 | 0 | 1
export function spellNote(note: Note, key: Key, staff: Staff, barState: Map<number, number>, numbered = true) {
  const { midi } = note
  const dead = note.type === 'dead' || !!note.effect?.dead
  const ghost = note.type === 'ghost' || !!note.effect?.ghost
  const kit = staff.clef === 'percussion'
  const [drumY, lane, label] = drums[midi] || [20, 4, String(midi)]
  // Match a diatonic scale tone first (including E#, B#, Cb and Fb across octave boundaries).
  const pc = mod(midi, 12)
  let step = naturals.findIndex((p, i) => mod(p + key.alterations[i], 12) === pc)
  if (step < 0) step = naturals.indexOf(pc)
  if (step < 0) step = naturals.indexOf(pc + (key.fifths < 0 ? 1 : -1))
  // Prefer the PDF's diatonic position when it still fits the edited pitch.
  const written = note.staffStep
  if (written != null && Number.isInteger(written) &&
      Math.abs(midi - 12 * Math.floor(written / 7) - naturals[mod(written, 7)]) <= 1) {
    step = mod(written, 7)
  }
  const alteration = mod(pc - naturals[step] + 6, 12) - 6
  const line = Math.floor((midi - alteration) / 12) * 7 + step
  const expected = barState.get(line) ?? key.alterations[step]
  const accidental = kit || dead || expected === alteration || note.type === 'tie' ? undefined : alteration as Accidental
  if (!kit && !dead && note.type !== 'tie') barState.set(line, alteration)
  const jp = numbered && !kit && !dead ? jianpu(midi, key.canonical, staff.clef, staff.base) : undefined
  const digit = kit ? label : dead ? 'X' : jp?.text.slice(-1) ?? ''
  const jpSign = jp?.text.slice(0, -1) ?? ''
  const octave = jp?.octave ?? 0
  const fret = dead ? 'X' : kit ? label : staff.pitchLanes || note.unplayable ? pitchName(midi) : String(note.fret)
  const tabText = ghost || note.type === 'tie' ? '(' + fret + ')' : fret
  return {
    note, accidental, dead, ghost, digit, jpSign, octave, tabText,
    cross: dead || kit && (lane < 3 || midi === 37),
    staffY: kit ? drumY : (staff.top - line) * 5,
    tabY: ((kit ? lane : Math.max(1, Math.min(note.string, staff.labels.length))) - 1) * 15,
    headX: 0, signX: 0, jpY: 0,
  }
}
export type Tone = ReturnType<typeof spellNote>
