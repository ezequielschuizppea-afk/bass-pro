import type { Beat, Header, Score, Track, ViewMode } from '../../types/score'
import { beatLength, quarters } from '../../utils/music'
import { flatSteps, keyInfo, sharpSteps, spellNote, staffInfo } from './pitch'
import type { Key, Staff, Tone } from './pitch'

type Meter = NonNullable<Header['timeSignature']>
export type Layers = { staff: boolean; tab: boolean; jp: boolean }
export type Cell = {
  beat: Beat; index: number; tones: Tone[]; rest: boolean; x: number; end: number
  left: number; right: number; space: number; lead: number; flags: number; dots: number
  tuple: number; group: string; beams: number; up: boolean; stemY: number
  high: number; low: number; jpHigh: number; jpLow: number; sustain: number
  techniques: string[]; captions: string[]; tabHalf: number
  tabLabels: { y: number; text: string; width: number; warning: boolean; tied: boolean }[]
}
export type Bar = {
  index: number; header: Header; key: Key; meter: Meter; cells: Cell[]
  tempo?: number; changeKey: boolean; changeTime: boolean; cancel: number[]
  x: number; end: number; start: number; width: number; deficit: number
  previous?: Cell; next?: Cell
}
export type System = {
  bars: Bar[]; layers: Layers; staff: Staff; width: number; height: number
  staffY: number; tabY: number; jpY: number; tabBottom: number; tabRhythm: number
  top: number; bottom: number; voltaY: number; captionY: number; techniqueY: number
  tupleY: number; lyricY: number; last: boolean
}
export const maxText = (s: string, max = 16) => s.length > max ? s.slice(0, max - 1) + '…' : s
export function textWidth(s: string, em: number) {
  let width = 0
  for (const ch of s) width += ch.charCodeAt(0) > 255 ? 1 : "ilI'. ".includes(ch) ? .33 : .61
  return width * em
}
const top = (set: number[], initial: number) => Math.min(initial, ...set)
const bottom = (set: number[], initial: number) => Math.max(initial, ...set)

function techniques(beat: Beat) {
  if (!beat.effect && !beat.notes.some(note => note.effect)) return []
  const effects = beat.notes.map(n => n.effect || {})
  const has = (s: string) => beat.effect?.[s] || effects.some(e => e[s])
  const tags: string[] = []
  if (has('slap')) tags.push('S')
  if (has('pop')) tags.push('P')
  if (has('tapping')) tags.push('T')
  if (has('palmMute')) tags.push('P.M.')
  if (has('letRing')) tags.push('let ring')
  if (has('vibrato')) tags.push('vibrato')
  if (has('trill')) tags.push('tr')
  const harmonic = effects.find(e => e.harmonic)?.harmonic
  if (harmonic) tags.push(harmonic[0].toUpperCase() + '.H.')
  const bend = effects.find(e => e.bend)?.bend
  if (bend) tags.push((bend.type === 'release' ? '↘' : '↗') +
    (bend.semitones === 2 ? 'full' : bend.semitones === 1 ? '½' : String(bend.semitones / 2)))
  if (beat.effect?.stroke) tags.push(beat.effect.stroke === 'up' ? '↑' : '↓')
  return tags
}

// A pulse is one beat in simple time, three eighths in compound time, and
// 3+2 or 2+2+3 in 5/8 and 7/8. Offsets are in quarter notes.
export function pulseAt(q: number, meter: Meter) {
  const t = q * meter.den / 4 + 1e-6
  if (meter.den < 8) return Math.floor(t)
  if (meter.num >= 6 && meter.num % 3 === 0) return Math.floor(t / 3)
  if (meter.num === 5) return t < 3 ? 0 : 1
  if (meter.num === 7) return Math.min(2, Math.floor(t / 2))
  return Math.floor(t / 2)
}

function makeCells(beats: Beat[], key: Key, meter: Meter, staff: Staff, layers: Layers,
  changes?: Header['tempoChanges']) {
  const state = new Map<number, number>()
  let offset = 0, tupletStart = -1, tupletLength = 0
  const cells: Cell[] = beats.map((beat, index) => {
    const d = beat.duration, triplet = d.tuplet?.enters || 0, duration = beatLength(beat)
    if (!triplet || tupletLength !== triplet || index >= tupletStart + triplet) {
      tupletStart = index
      tupletLength = triplet
    }
    const tuple = triplet ? tupletStart : -1
    const group = beat.graceNotes ? 'g' + index : triplet ? 't' + tuple : 'p' + pulseAt(offset, meter)
    const start = offset
    offset += duration
    const tones = (beat.isRest ? [] : beat.notes).map(n => spellNote(n, key, staff, state, layers.jp))
      .sort((a, b) => a.note.midi - b.note.midi)
    let high = tones[0]?.staffY ?? 20, low = high
    const dots = d.doubleDotted ? 2 : d.dotted ? 1 : 0
    const flags = Math.max(0, Math.round(Math.log2(d.value)) - 2)
    const sustain = Math.max(0, Math.floor(4 / d.value * [1, 1.5, 1.75][dots]) - 1)
    let jpHigh = -7, jpLow = 9 + flags * 3
    const tabLabels: Cell['tabLabels'] = []
    let tabHalf = 7
    tones.forEach((tone, i) => {
      high = Math.min(high, tone.staffY)
      low = Math.max(low, tone.staffY)
      if (staff.pitchLanes) tone.tabY = (tones.length - 1 - i) * 15
      if (layers.tab) {
        // Distinct chords may share a lane for kit articulations or
        // unplayable fingerings. Preserve all labels without overprinting.
        const lane = tabLabels.find(t => t.y === tone.tabY)
        if (lane) {
          lane.text += '/' + tone.tabText
          lane.width = textWidth(lane.text, 13) + 4
          lane.warning ||= !!tone.note.unplayable
          lane.tied &&= tone.note.type === 'tie'
          tabHalf = Math.max(tabHalf, lane.width / 2)
        } else {
          const width = textWidth(tone.tabText, 13) + 4
          tabLabels.push({ y: tone.tabY, text: tone.tabText, width, warning: !!tone.note.unplayable,
            tied: tone.note.type === 'tie' })
          tabHalf = Math.max(tabHalf, width / 2)
        }
      }
      if (!layers.jp) return
      const above = Math.max(0, tone.octave) * 4, below = Math.max(0, -tone.octave) * 4
      tone.jpY = i ? jpHigh - 11 - below : 0
      jpHigh = tone.jpY - 8 - above
      if (!i) jpLow += below
    })
    const tags = techniques(beat)
    const captions = [beat.chord, beat.text, beat.tempo && index ? '♩ ' + beat.tempo : '']
      .filter((v): v is string => !!v)
    if (changes && duration) for (const mark of changes) {
      const at = mark.position * meter.num * 4 / meter.den
      if (at > 0 && at >= start - 1e-6 && at < offset - 1e-6 && mark.bpm !== beat.tempo) {
        captions.push('♩ ' + mark.bpm + (mark.linear ? ' →' : ''))
      }
    }
    const cell: Cell = {
      beat, index, tones, rest: !tones.length, x: 0, end: 0, left: 0, right: 0, space: 0, lead: 0,
      flags, dots, tuple, group, beams: -1, up: false, stemY: 0, high, low, jpHigh, jpLow, sustain,
      techniques: tags, captions, tabHalf, tabLabels,
    }
    return cell
  })

  // Assign a single direction per continuous beam group. Adjacent seconds
  // swap sides of the stem. Accidentals stack left in non-overlapping columns.
  for (let i = 0; i < cells.length;) {
    let end = i + 1
    const first = cells[i]
    if (!first.rest && first.flags) {
      while (end < cells.length && cells[end].group === first.group && cells[end].flags && !cells[end].rest) end++
    }
    const run = cells.slice(i, end)
    const high = top(run.map(c => c.high), 20), low = bottom(run.map(c => c.low), 20)
    for (const cell of run) {
      cell.up = high + low > 40
      if (run.length > 1) cell.beams = i
      const tones = cell.tones.slice().sort((a, b) => cell.up ? b.staffY - a.staffY : a.staffY - b.staffY)
      const columns: number[] = []
      tones.forEach((tone, j) => {
        const prev = tones[j - 1]
        if (prev && Math.abs(prev.staffY - tone.staffY) <= 5 && !prev.headX) tone.headX = cell.up ? 10 : -10
      })
      const leftHead = top(tones.map(t => t.headX), 0)
      for (const tone of tones) {
        if (tone.accidental === undefined) continue
        let col = columns.findIndex(y => Math.abs(y - tone.staffY) > 21)
        if (col === -1) col = columns.length
        columns[col] = tone.staffY
        tone.signX = leftHead - (tone.ghost ? 17 : 12) - col * 9
      }
      const d = cell.beat.duration
      const labelWidth = Math.max(cell.captions.length ? textWidth(maxText(cell.captions.join('  ')), 12) : 0,
        cell.beat.lyrics ? textWidth(maxText(cell.beat.lyrics), 12) : 0,
        cell.techniques.length ? textWidth(cell.techniques.join(' '), 10) : 0)
      const lead = Math.max(layers.staff ? 8 - leftHead + columns.length * 9 : 0, layers.tab ? cell.tabHalf : 0,
        layers.jp ? (tones.some(t => t.jpSign) ? 16 : 8) : 0, labelWidth / 2)
      const tail = Math.max(layers.staff ? 8 + bottom(tones.map(t => t.headX), 0) + cell.dots * 5 : 0,
        layers.tab ? cell.tabHalf : 0, layers.jp ? 7 + cell.sustain * 19 + cell.dots * 4 : 0, labelWidth / 2)
      const space = Math.max(lead + tail + (cell.beat.graceNotes ? 4 : 7),
        cell.beat.graceNotes ? 20 : 15 + 24 * Math.sqrt(quarters(d)))
      cell.space = space
      cell.lead = lead + (space - lead - tail) * .34
    }
    i = end
  }
  return { cells, offset }
}

function stems(cells: Cell[]) {
  for (let i = 0; i < cells.length;) {
    const first = cells[i]
    let end = i + 1
    if (first.beams >= 0) while (end < cells.length && cells[end].beams === i) end++
    const run = cells.slice(i, end), last = run[run.length - 1]
    const up = first.up
    const edge = (c: Cell) => up ? c.high : c.low
    const slope = Math.max(-6, Math.min(6, (edge(last) - edge(first)) * .35)) / Math.max(1, last.x - first.x)
    const shift = (c: Cell) => slope * (c.x - first.x)
    const targets = run.map(c => {
      const length = Math.max(28, 17 + 5 * c.flags)
      const extend = Math.max(20, length - (c.low - c.high))
      return edge(c) + (up ? -extend : extend) - shift(c)
    })
    const y = up ? top(targets, 20) : bottom(targets, 20)
    for (const cell of run) cell.stemY = y + shift(cell)
    i = end
  }
}

export function signatures(bar: Bar, first: boolean, layers: Layers, staff: Staff) {
  const showKey = first || bar.changeKey
  const signs = showKey && layers.staff && staff.clef !== 'percussion'
  const fifths = signs ? bar.key.fifths : 0
  const cancel = signs ? bar.cancel : []
  const keyWidth = Math.max((cancel.length + Math.abs(fifths)) * 9, layers.jp && showKey ? 1 : 0)
  const time = bar.changeTime
  const meterWidth = time ? Math.max(bar.meter.num, bar.meter.den) >= 10 ? 33 : 23 : 0
  const keyX = (first ? 38 : 5) + (bar.header.repeatOpen ? 17 : 0)
  const timeX = Math.max(keyX + keyWidth, (layers.jp || !layers.staff) && showKey ? keyX + (first && layers.jp ? 0 : 32) : 0)
  return { showKey, fifths, cancel, time, keyX, timeX, width: timeX + meterWidth + 4 }
}

// Balance ragged last systems against excessive compression. A dense bar can
// occupy a whole system without reducing the scale of every other system.
function split(bars: Bar[], layers: Layers, staff: Staff, width: number) {
  const cost = Array(bars.length + 1).fill(0), next: number[] = []
  for (let i = bars.length - 1; i >= 0; i--) {
    let used = 0
    cost[i] = Infinity
    for (let j = i; j < Math.min(bars.length, i + 8); j++) {
      used += bars[j].width + signatures(bars[j], i === j, layers, staff).width
      if (used > width * 1.14 && j !== i) break
      const gap = (width - used) / width
      const penalty = gap * gap * (gap < 0 ? 5 : j === bars.length - 1 ? .65 : 1)
      const candidate = penalty + .045 + cost[j + 1]
      if (candidate < cost[i]) {
        cost[i] = candidate
        next[i] = j + 1
      }
    }
  }
  const rows: Bar[][] = []
  for (let i = 0; i < bars.length; i = next[i]) rows.push(bars.slice(i, next[i]))
  return rows
}

function system(bars: Bar[], width: number, layers: Layers, staff: Staff, last: boolean): System {
  const prefixes = bars.map((bar, i) => signatures(bar, !i, layers, staff).width)
  const fixed = prefixes.reduce((sum, n) => sum + n, 0)
  const flexible = bars.reduce((sum, bar) => sum + bar.width, 0)
  width = Math.max(width, fixed + flexible * .87 + 10)
  const scale = (width - fixed - 10) / flexible
  let x = 5
  bars.forEach((bar, i) => {
    bar.x = x
    bar.start = x += prefixes[i]
    bar.end = x + bar.width * scale
    const span = bar.cells.reduce((sum, c) => sum + c.space, 0)
    const stretch = span ? (bar.end - x - (bar.header.repeatClose ? 17 : 6)) / span : 1
    for (const c of bar.cells) {
      c.left = x
      c.x = bar.cells.length === 1 && c.rest && (!layers.jp || !c.sustain)
        ? x + c.space * stretch / 2 : x + c.lead + (stretch - 1) * c.space * .27
      c.right = x += c.space * stretch
    }
    bar.cells.forEach((c, j) => { c.end = bar.cells[j + 1]?.x ?? x })
    stems(bar.cells)
    x = bar.end
  })
  const cells = bars.flatMap(b => b.cells)
  const volta = bars.some(b => b.header.repeatAlternative)
  const caption = cells.some(c => c.captions.length)
  const technique = cells.some(c => c.techniques.length)
  const tuple = cells.some(c => c.tuple >= 0)
  const lyrics = cells.some(c => c.beat.lyrics)
  const slurs = cells.concat(bars[0].previous || []).some(c => c.tones.some(t =>
    t.note.effect?.hammer || t.note.effect?.slur || t.note.effect?.slide === 'legato' || t.note.type === 'tie'))
  const voltaY = 28, captionY = voltaY + (volta ? 19 : 0) + 9
  const techniqueY = captionY + (caption ? 16 : 0)
  const tupleY = techniqueY + (technique ? 15 : 0)
  const topY = tupleY + (tuple ? 14 : 0) - 2
  const stem = (c: Cell) => !c.rest && c.beat.duration.value > 1 ? c.stemY : 20
  const highest = top(cells.map(c => Math.min(c.high - (slurs ? 13 : 7), stem(c) - 3)), staff.clef.startsWith('treble') ? -16 : -8)
  const lowest = bottom(cells.map(c => Math.max(c.low + (slurs ? 13 : 7), stem(c) + 3)),
    staff.clef.startsWith('treble') ? staff.octave ? 68 : 58 : 48)
  const staffY = topY - highest
  const afterStaff = layers.staff ? staffY + lowest + 9 : topY
  const tabY = afterStaff + (slurs ? 19 : 10)
  const tabBottom = tabY + (staff.labels.length - 1) * 15
  const tabRhythm = tabBottom + 29
  const afterTab = layers.tab ? tabBottom + (layers.staff ? 17 : 42) : afterStaff
  const jpY = afterTab - top(cells.map(c => c.jpHigh), -10) + (slurs ? 16 : 8)
  const afterJp = layers.jp ? jpY + bottom(cells.map(c => c.jpLow), 12) + 8 : afterTab
  const lyricY = afterJp + 13
  return {
    bars, layers, staff, width, height: afterJp + (lyrics ? 22 : 0) + 13, staffY, tabY, jpY,
    tabBottom, tabRhythm, top: topY - 3, bottom: afterJp, voltaY, captionY, techniqueY, tupleY, lyricY, last,
  }
}

export function layout(score: Score, track: Track, view: ViewMode, width: number): System[] {
  const staff = staffInfo(track)
  // A vocal or keyboard part defaults to staff notation. Explicit TAB/All
  // views can still show named pitches, without inventing strings or frets.
  const layers = { staff: view === 'all' || view.includes('staff'),
    tab: view === 'all' || view === 'tab' || (view === 'staff_tab' && !staff.pitchLanes),
    jp: view === 'all' || view.includes('jianpu') }
  let keyName = score.meta.keySignature || 'CMajor'
  let key = keyInfo(keyName)
  let meter = score.meta.timeSignature || { num: 4, den: 4 }
  let tempo = score.meta.tempo
  const bars: Bar[] = track.measures.map((measure, index) => {
    const header = score.measures[index] || { number: index + 1 }
    const previous = key, oldMeter = meter
    if (header.keySignature && header.keySignature !== keyName) {
      keyName = header.keySignature
      key = keyInfo(keyName)
    }
    if (header.timeSignature) meter = header.timeSignature
    const changeKey = index > 0 && key.fifths !== previous.fifths
    const changeTime = index === 0 || oldMeter.num !== meter.num || oldMeter.den !== meter.den
    const common = key.fifths * previous.fifths > 0 ? Math.abs(key.fifths) : 0
    const cancel = changeKey ? (previous.fifths > 0 ? sharpSteps : flatSteps).slice(common, Math.abs(previous.fifths)) : []
    const nextTempo = header.tempo || header.tempoChanges?.find(mark => !mark.position)?.bpm ||
      measure.beats[0]?.tempo || tempo
    const bpm = !index || nextTempo !== tempo ? nextTempo : undefined
    tempo = nextTempo
    for (const beat of measure.beats) if (beat.tempo) tempo = beat.tempo
    if (header.tempoChanges) for (const mark of header.tempoChanges) if (mark.position > 0) tempo = mark.bpm
    const { cells, offset } = makeCells(measure.beats, key, meter, staff, layers, header.tempoChanges)
    const beatWidth = cells.reduce((w, c) => w + c.space, 0)
    const markerWidth = header.marker?.title ? textWidth(maxText(header.marker.title, 14), 11) + 20 : 0
    const width = Math.max(110, markerWidth + 35 + (bpm ? 48 : 0), beatWidth + (header.repeatClose ? 17 : 6))
    const deficit = offset - meter.num * 4 / meter.den
    return { index, header, key, meter, cells, tempo: bpm, changeKey, changeTime, cancel, width, deficit,
      x: 0, end: 0, start: 0 }
  })
  bars.forEach((bar, i) => {
    const prev = bars[i - 1]?.cells
    bar.previous = prev?.[prev.length - 1]
    bar.next = bars[i + 1]?.cells[0]
  })
  const rows = split(bars, layers, staff, width)
  return rows.map((row, index) => system(row, width, layers, staff, index === rows.length - 1))
}
