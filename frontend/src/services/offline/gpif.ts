// Pure TypeScript GPIF parser for GP6 (.gpx) & GP7/8 (.gp) scores, including
// embedded BackingTrack audio extraction (via Blob object URLs) and SyncPoint automations.

import type { BackingTrack, Beat, Duration, Header, Meter, Note, NoteEffect, Score, SyncPoint, Track } from '../../types/score'
import { quarters, uid } from '../../utils/music'
import { OfflineZip, detectAudioMime } from './zip'

const SCORE_ENTRY = 'Content/score.gpif'
const VALUES: Record<string, number> = {
  Whole: 1, Half: 2, Quarter: 4, Eighth: 8, '16th': 16, '32nd': 32, '64th': 64, '128th': 128,
}
const DYNAMICS: Record<string, number> = {
  PPP: 16, PP: 32, P: 48, MP: 64, MF: 80, F: 96, FF: 112, FFF: 127,
}
const SLIDES = ['shift', 'legato', 'outDown', 'outUp', 'inBelow', 'inAbove']
const GP6_KIT = [36, 38, 56, 56, 56, 43, 45, 47, 48, 50, 42, 44, 57, 49, 55, 51, 52]
const GP6_VARIANTS: Record<string, number> = {
  '1,1': 40, '1,2': 37, '10,1': 46, '10,2': 46, '15,1': 59, '15,2': 53,
}
const TRACK_COLORS = ['#6ee3cb', '#ffbe78', '#7aa2ff', '#ff7b9c', '#a8d96e', '#d699ff', '#5fd2ff', '#ffb36b']
const FIFTHS_TO_KEY: Record<number, string> = {
  [-7]: 'CMajorFlat', [-6]: 'GMajorFlat', [-5]: 'DMajorFlat', [-4]: 'AMajorFlat',
  [-3]: 'EMajorFlat', [-2]: 'BMajorFlat', [-1]: 'FMajor', 0: 'CMajor',
  1: 'GMajor', 2: 'DMajor', 3: 'AMajor', 4: 'EMajor', 5: 'BMajor',
  6: 'FMajorSharp', 7: 'CMajorSharp',
}
const NOTE_STEPS = 'C D EF G A B'
const UTF8 = new TextDecoder('utf-8', { fatal: false })

function child(el: Element | null | undefined, tag: string): Element | null {
  if (!el) return null
  for (let i = 0; i < el.children.length; i++) {
    const c = el.children[i]
    if (c.localName === tag) return c
  }
  return null
}

function children(el: Element | null | undefined, tag: string): Element[] {
  if (!el) return []
  const out: Element[] = []
  for (let i = 0; i < el.children.length; i++) {
    const c = el.children[i]
    if (c.localName === tag) out.push(c)
  }
  return out
}

function findPath(el: Element | null | undefined, path: string): Element | null {
  let cur: Element | null = el ?? null
  for (const part of path.split('/')) {
    cur = child(cur, part)
    if (!cur) return null
  }
  return cur
}

function textOf(el: Element | null | undefined, path = '', fallback = ''): string {
  const target = path ? findPath(el, path) : el
  return (target?.textContent ?? '').trim() || fallback
}

function enabled(el: Element | null | undefined): boolean {
  if (!el) return false
  const v = (textOf(el, 'Enable') || el.textContent || '').trim().toLowerCase()
  return v !== 'false' && v !== '0' && v !== 'off'
}

function parsePitch(raw: string, loc: string): number {
  const n = Number(raw)
  if (!Number.isInteger(n) || n < 0 || n > 127) {
    throw new Error(`${loc}: MIDI 音高 ${raw} 超出 0–127 范围`)
  }
  return n
}

function propMap(el: Element): Map<string, Element> {
  const map = new Map<string, Element>()
  const props = child(el, 'Properties')
  for (const p of children(props, 'Property')) {
    const name = p.getAttribute('name')
    if (name) map.set(name, p)
  }
  return map
}

function findAllByName(el: Element, tag: string): Element[] {
  const out: Element[] = []
  const stack: Element[] = [el]
  while (stack.length) {
    const cur = stack.pop()!
    for (let i = cur.children.length - 1; i >= 0; i--) {
      const c = cur.children[i]
      if (c.localName === tag) out.push(c)
      stack.push(c)
    }
  }
  return out
}

function findPropTuning(el: Element): { tuning: number[]; capo: number; fretCount: number } {
  let tuning: number[] = []
  let capo = 0
  let fretCount = 24
  for (const p of findAllByName(el, 'Property')) {
    const nm = p.getAttribute('name')
    if (nm === 'Tuning' && !tuning.length) {
      const raw = textOf(p, 'Pitches').split(/\s+/).filter(Boolean)
      if (raw.length) tuning = raw.map(x => parsePitch(x, 'Tuning')).reverse()
    } else if (nm === 'CapoFret') {
      capo = Math.max(0, Math.min(127, parseInt(textOf(p, 'Fret', '0'), 10) || 0))
    } else if (nm === 'FretCount') {
      fretCount = Math.max(1, parseInt(textOf(p, 'Number', '24'), 10) || 24)
    }
  }
  return { tuning, capo, fretCount }
}

function parseRhythm(el: Element): Duration {
  const dot = child(el, 'AugmentationDot')
  const ndots = dot ? parseInt(dot.getAttribute('count') || '1', 10) || 1 : 0
  const dur: Duration = { value: VALUES[textOf(el, 'NoteValue')] ?? 4, dotted: ndots === 1 }
  if (ndots > 1) dur.doubleDotted = true
  const tup = child(el, 'PrimaryTuplet')
  if (tup) {
    const enters = parseInt(tup.getAttribute('num') || '1', 10)
    const times = parseInt(tup.getAttribute('den') || '1', 10)
    if (enters >= 1 && enters <= 128 && times >= 1 && times <= 128) {
      dur.tuplet = { enters, times }
    }
  }
  return dur
}

function parseBend(props: Map<string, Element>): NonNullable<NoteEffect['bend']> {
  const val = (name: string, def = 0): number => {
    const raw = parseFloat(textOf(props.get('Bend' + name), 'Float', String(def)))
    return Number.isFinite(raw) ? raw : def
  }
  const origin = val('OriginValue')
  const dest = val('DestinationValue')
  const middle = val('MiddleValue', dest)
  const pts: [number, number][] = [[val('OriginOffset'), origin]]
  if (props.has('BendMiddleValue')) {
    pts.push([val('MiddleOffset1', 50), middle], [val('MiddleOffset2', 50), middle])
  }
  pts.push([val('DestinationOffset', 100), dest])
  const peak = Math.max(origin, middle, dest)
  const type = dest < peak ? 'release' : origin ? 'prebend' : 'bend'
  pts.sort((a, b) => a[0] - b[0])
  return {
    type,
    semitones: peak / 50,
    points: pts.map(([x, y]) => ({ offset: x / 100, semitones: y / 50 })),
  }
}

interface NoteTemplate {
  string?: number
  fret?: number
  midi?: number
  concert?: number
  transposed?: number
  articulation?: number
  type: string
  effect: NoteEffect
}

function parseNoteTemplate(el: Element): NoteTemplate {
  const nid = el.getAttribute('id') || '?'
  const props = propMap(el)
  const fx: NoteEffect = {}
  const src: NoteTemplate = { type: 'normal', effect: fx }

  if (props.has('String')) src.string = parseInt(textOf(props.get('String'), 'String', '0'), 10)
  if (props.has('Fret')) {
    const fv = parseInt(textOf(props.get('Fret'), 'Fret', '0'), 10)
    if (!Number.isInteger(fv) || fv < -127 || fv > 127) throw new Error(`Note ${nid}: 无效品格`)
    src.fret = fv
  }
  for (const tag of ['Midi', 'MidiNumber']) {
    if (props.has(tag)) {
      const p = props.get(tag)!
      const raw = textOf(p, 'Number') || textOf(p, 'Midi') || textOf(p)
      src.midi = parsePitch(raw, `Note ${nid}`)
      break
    }
  }
  const artRaw = textOf(el, 'InstrumentArticulation')
  if (artRaw) src.articulation = parseInt(artRaw, 10)
  if (props.has('Element') && src.midi === undefined) {
    const element = parseInt(textOf(props.get('Element'), 'Element', '-1'), 10)
    const variation = parseInt(textOf(props.get('Variation'), 'Variation', '0'), 10)
    if (element >= 0 && element < GP6_KIT.length) {
      src.midi = GP6_VARIANTS[`${element},${variation}`] ?? GP6_KIT[element]
    }
  }
  for (const [tag, key] of [['ConcertPitch', 'concert'], ['TransposedPitch', 'transposed']] as const) {
    if (!props.has(tag)) continue
    const p = child(props.get(tag), 'Pitch')
    const step = textOf(p, 'Step')
    const oct = textOf(p, 'Octave')
    if (step && NOTE_STEPS.includes(step) && oct && oct !== '-1') {
      const acc = textOf(p, 'Accidental')
      const alter = acc === '#' ? 1 : acc === 'b' ? -1 : acc === 'x' || acc === '##' ? 2 : acc === 'bb' ? -2 : 0
      src[key] = 12 * parseInt(oct, 10) + NOTE_STEPS.indexOf(step) + alter
    }
  }

  const boolFlags: [string, string][] = [
    ['Muted', 'dead'], ['PalmMuted', 'palmMute'], ['HopoOrigin', 'hammer'],
    ['HopoDestination', 'hopoDestination'], ['Tapped', 'tapping'],
    ['LetRing', 'letRing'], ['Vibrato', 'vibrato'], ['Staccato', 'staccato'],
    ['AccentuatedNote', 'accent'], ['HeavyAccentuatedNote', 'heavyAccent'],
    ['GhostNote', 'ghost'],
  ]
  for (const [tag, flag] of boolFlags) {
    if (enabled(props.get(tag)) || enabled(child(el, tag))) fx[flag] = true
  }
  const anti = textOf(el, 'AntiAccent').toLowerCase()
  if (anti === 'normal' || anti === 'ghost') fx.ghost = true
  const accent = parseInt(textOf(el, 'Accent', '0'), 10) || 0
  if (accent & 1) fx.staccato = true
  if (accent & 4) fx.accent = true
  if (accent & 8) fx.heavyAccent = true
  if (props.has('Slide')) {
    const flags = parseInt(textOf(props.get('Slide'), 'Flags', '2'), 10) || 0
    const slides = SLIDES.filter((_, i) => flags & (1 << i))
    if (slides.length) fx.slide = slides[0]
  }
  if (props.has('HarmonicType') || enabled(props.get('Harmonic')) || enabled(child(el, 'Harmonic'))) {
    const p = props.get('HarmonicType')
    const kind = (textOf(p, 'HType') || textOf(p, 'Type') || textOf(el, 'Harmonic')).toLowerCase()
    fx.harmonic = kind === 'tapped' || kind === 'tap' ? 'tap'
      : kind === 'pinch' ? 'pinch'
      : kind === 'artificial' ? 'artificial'
      : kind === 'semi' ? 'semi' : 'natural'
  }
  if (enabled(props.get('Bended')) || props.has('BendDestinationValue') || props.has('BendMiddleValue') || props.has('BendOriginValue')) {
    fx.bend = parseBend(props)
  }
  const trill = textOf(el, 'Trill')
  if (trill) {
    fx.trill = true
    fx.trillMidi = parseInt(trill, 10)
  }
  const tie = child(el, 'Tie')
  if (tie) {
    if (tie.getAttribute('origin') === 'true' || tie.getAttribute('origin') === '1') fx.tieOrigin = true
    if (tie.getAttribute('destination') === 'true' || tie.getAttribute('destination') === '1') fx.tieDestination = true
  }
  src.type = fx.tieDestination ? 'tie' : fx.dead ? 'dead' : fx.ghost ? 'ghost' : 'normal'
  return src
}

interface BeatTemplate {
  duration: Duration
  refs: [string, NoteTemplate][]
  velocity: number
  extra: Partial<Beat>
}

function parseAutomations(parent: Element | null | undefined) {
  const list: { type: string; bar: number; position: number; linear: boolean; value: string; raw: Element }[] = []
  const autos = child(parent, 'Automations')
  for (const a of children(autos, 'Automation')) {
    const position = parseFloat(textOf(a, 'Position', '0'))
    if (!Number.isFinite(position)) continue
    list.push({
      type: textOf(a, 'Type'),
      bar: parseInt(textOf(a, 'Bar', '0'), 10) || 0,
      position,
      linear: textOf(a, 'Linear') === 'true',
      value: textOf(a, 'Value'),
      raw: a,
    })
  }
  return list
}

function defaultClefForTuning(tuning: number[], isPerc: boolean): string {
  if (isPerc) return 'percussion'
  if (!tuning.length) return 'treble'
  const low = Math.min(...tuning)
  return low <= 45 ? 'bass' : 'treble'
}

// Convert a fraction of a quarter note to the nearest standard Duration tuple (for merged multi-voice beats).
function splitQuarters(len: number): Duration[] {
  const table: [number, Duration][] = [
    [4, { value: 1 }], [3, { value: 2, dotted: true }], [2, { value: 2 }],
    [1.5, { value: 4, dotted: true }], [1, { value: 4 }],
    [0.75, { value: 8, dotted: true }], [0.5, { value: 8 }],
    [0.375, { value: 16, dotted: true }], [0.25, { value: 16 }],
    [1 / 6, { value: 8, tuplet: { enters: 3, times: 2 } }],
    [0.125, { value: 32 }], [0.0625, { value: 64 }],
  ]
  const out: Duration[] = []
  let rem = len
  for (let guard = 0; guard < 12 && rem > 1e-4; guard++) {
    const match = table.find(([q]) => q <= rem + 1e-4)
    if (!match) break
    out.push({ ...match[1] })
    rem -= match[0]
  }
  return out.length ? out : [{ value: 16 }]
}

function combineVoices(lanes: Beat[][], meter: Meter, nextBeatId: () => string): Beat[] {
  const active = lanes.filter(l => l.length > 0)
  if (!active.length) return [{ id: nextBeatId(), duration: { value: meter.den }, isRest: true, notes: [] }]
  if (active.length === 1) return active[0]

  // Collect grace notes at bar onset and merge all non-grace notes by exact onset quarter position.
  const events: { at: number; beat: Beat; notes: Note[] }[] = []
  const onsets = new Set<number>()
  for (const lane of active) {
    let q = 0
    for (const b of lane) {
      if (b.graceNotes) {
        events.push({ at: Math.round(q * 960) / 960, beat: b, notes: b.notes })
        continue
      }
      const key = Math.round(q * 960) / 960
      onsets.add(key)
      events.push({ at: key, beat: b, notes: b.notes })
      q += quarters(b.duration)
    }
  }
  const barLen = Math.max(meter.num * 4 / meter.den, ...[...onsets])
  onsets.add(Math.round(barLen * 960) / 960)
  const grid = [...onsets].sort((a, b) => a - b)

  const out: Beat[] = []
  for (let gi = 0; gi < grid.length - 1; gi++) {
    const start = grid[gi]
    const span = grid[gi + 1] - start
    if (span <= 1e-4) continue
    const matching = events.filter(e => !e.beat.graceNotes && Math.abs(e.at - start) < 1e-3)
    const graces = events.filter(e => e.beat.graceNotes && Math.abs(e.at - start) < 1e-3)
    for (const g of graces) out.push(g.beat)
    const notes: Note[] = []
    let extra: Partial<Beat> = {}
    for (const ev of matching) {
      for (const n of ev.notes) notes.push(n)
      if (!extra.lyrics && ev.beat.lyrics) extra.lyrics = ev.beat.lyrics
      if (!extra.chord && ev.beat.chord) extra.chord = ev.beat.chord
      if (!extra.text && ev.beat.text) extra.text = ev.beat.text
      if (!extra.effect && ev.beat.effect) extra.effect = ev.beat.effect
    }
    const parts = splitQuarters(span)
    parts.forEach((dur, idx) => {
      const beatNotes = idx === 0
        ? notes
        : notes.map(n => ({ ...n, type: 'tie', continuation: true }))
      out.push({
        id: nextBeatId(),
        duration: dur,
        isRest: beatNotes.length === 0,
        notes: beatNotes,
        ...(idx === 0 ? extra : {}),
      })
    })
  }
  return out.length ? out : active[0]
}

function parseSyncPoints(masterTrack: Element | null, barCount: number): SyncPoint[] {
  const out: SyncPoint[] = []
  for (const a of parseAutomations(masterTrack)) {
    if (a.type !== 'SyncPoint') continue
    const val = child(a.raw, 'Value')
    if (!val) continue
    const bar = Number.isInteger(a.bar) ? a.bar : parseInt(textOf(val, 'BarIndex', '0'), 10)
    const barOcc = parseInt(textOf(val, 'BarOccurrence', '0'), 10) || 0
    const frameOffset = Math.round(parseFloat(textOf(val, 'FrameOffset', '0')) || 0)
    const modTempo = parseFloat(textOf(val, 'ModifiedTempo', '0'))
    const origRaw = textOf(val, 'OriginalTempo')
    const origTempo = origRaw ? parseFloat(origRaw) : undefined
    if (bar < 0 || bar >= barCount || !Number.isFinite(a.position) || a.position < 0 || a.position > 1 ||
        !Number.isFinite(modTempo) || modTempo < 1 || modTempo > 1000) continue
    const sp: SyncPoint = { bar, position: a.position, frameOffset, modifiedTempo: Math.round(modTempo * 1e6) / 1e6 }
    if (origTempo !== undefined && Number.isFinite(origTempo) && origTempo > 0) {
      sp.originalTempo = Math.round(origTempo * 1e6) / 1e6
    }
    if (barOcc) sp.barOccurrence = barOcc
    out.push(sp)
  }
  out.sort((a, b) => a.bar - b.bar || a.position - b.position || (a.barOccurrence ?? 0) - (b.barOccurrence ?? 0))
  return out
}

function basenameAny(p: string): string {
  const norm = p.replace(/\\/g, '/')
  const idx = norm.lastIndexOf('/')
  return idx >= 0 ? norm.slice(idx + 1) : norm
}

async function extractBackingTrack(root: Element, zip: OfflineZip | null, barCount: number): Promise<BackingTrack | undefined> {
  const bt = child(root, 'BackingTrack')
  if (!bt) return undefined
  const assets = new Map<string, { originalPath: string; embeddedPath: string; sha1: string }>()
  for (const el of children(child(root, 'Assets'), 'Asset')) {
    assets.set(el.getAttribute('id') || '', {
      originalPath: textOf(el, 'OriginalFilePath'),
      embeddedPath: textOf(el, 'EmbeddedFilePath'),
      sha1: textOf(el, 'OriginalFileSha1'),
    })
  }
  const aid = textOf(bt, 'AssetId', '')
  const asset = assets.get(aid) ?? (assets.size === 1 ? [...assets.values()][0] : undefined)
  const originalPath = asset?.originalPath ?? ''
  const embeddedPath = asset?.embeddedPath ?? ''
  const sha1 = asset?.sha1 ?? ''
  const originalName = originalPath ? basenameAny(originalPath) : ''
  const rawName = textOf(bt, 'Name', 'Audio Track')
  const state = textOf(bt, 'PlaybackState', 'Default')
  const enabledVal = textOf(bt, 'Enabled', 'true').toLowerCase()
  const params = textOf(findPath(bt, 'ChannelStrip/Parameters')).split(/\s+/).filter(Boolean)
  const pan = params.length > 11 ? Math.max(0, Math.min(127, Math.round(parseFloat(params[11]) * 127))) : 64
  const volume = params.length > 12 ? Math.max(0, Math.min(127, Math.round(parseFloat(params[12]) * 127))) : 100
  const framePadding = Math.round(parseFloat(textOf(bt, 'FramePadding', '0')) || 0)
  const semitones = Math.round(parseFloat(textOf(bt, 'Semitones', '0')) || 0)
  const cents = Math.round(parseFloat(textOf(bt, 'Cents', '0')) || 0)
  const syncPoints = parseSyncPoints(child(root, 'MasterTrack'), barCount)

  const info: BackingTrack = {
    id: uid(),
    name: (rawName === '' || rawName === 'Audio Track') && originalName ? originalName : rawName,
    originalName: originalName || rawName,
    mimeType: 'application/octet-stream',
    enabled: enabledVal !== 'false' && enabledVal !== '0' && enabledVal !== 'off',
    muted: state === 'Mute',
    solo: state === 'Solo',
    volume: Number.isFinite(volume) ? volume : 100,
    pan: Number.isFinite(pan) ? pan : 64,
    framePadding: Number.isFinite(framePadding) ? framePadding : 0,
    sampleRate: 44100,
    semitones,
    cents,
    syncPoints,
    useSyncPoints: syncPoints.length > 0,
    hasAudio: false,
    missing: true,
    source: 'missing',
  }

  if (zip) {
    const assetEntries = zip.entries.filter(e => e.name.startsWith('Content/Assets/') && !e.name.endsWith('/'))
    let match = embeddedPath ? assetEntries.find(e => e.name === embeddedPath.replace(/\\/g, '/')) : undefined
    if (!match && embeddedPath) {
      const low = embeddedPath.replace(/\\/g, '/').toLowerCase()
      match = assetEntries.find(e => e.name.toLowerCase() === low)
    }
    if (!match && embeddedPath) {
      const stem = basenameAny(embeddedPath).split('.')[0].trim().toLowerCase()
      if (stem.length >= 8) match = assetEntries.find(e => basenameAny(e.name).toLowerCase().includes(stem))
    }
    if (!match && sha1.length >= 8) {
      const hint = sha1.slice(0, 12).toLowerCase()
      match = assetEntries.find(e => basenameAny(e.name).toLowerCase().includes(hint))
    }
    if (!match && assetEntries.length === 1) match = assetEntries[0]

    if (match) {
      const data = await zip.readBytes(match)
      const mime = detectAudioMime(data.subarray(0, 32), originalName || basenameAny(match.name))
      const copy = new Uint8Array(data.byteLength)
      copy.set(data)
      const blob = new Blob([copy], { type: mime })
      info.mimeType = mime
      info.size = data.byteLength
      info.audioUrl = URL.createObjectURL(blob)
      info.hasAudio = true
      info.missing = false
      info.source = 'embedded'
    }
  }
  return info
}

function parseXmlBytes(bytes: Uint8Array): Element {
  const clean = UTF8.decode(bytes).replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, '')
  const doc = new DOMParser().parseFromString(clean, 'application/xml')
  const err = doc.getElementsByTagName('parsererror')[0]
  if (err) {
    throw new Error('无法解析曲谱 XML 数据：' + (err.textContent || '').slice(0, 100))
  }
  return doc.documentElement
}

export async function parseGpifXml(xmlBytes: Uint8Array, filename = '', zip: OfflineZip | null = null): Promise<Score> {
  const root = parseXmlBytes(xmlBytes)
  const masterBars = children(child(root, 'MasterBars'), 'MasterBar')
  const trackEls = children(child(root, 'Tracks'), 'Track')
  if (!masterBars.length || !trackEls.length) {
    throw new Error('曲谱缺少小节或音轨数据')
  }

  // Sort tracks by MasterTrack/Tracks order
  const order = textOf(findPath(root, 'MasterTrack/Tracks')).split(/\s+/).filter(Boolean)
  if (order.length) {
    const rank = new Map(order.map((id, i) => [id, i]))
    trackEls.sort((a, b) => (rank.get(a.getAttribute('id') || '') ?? order.length) - (rank.get(b.getAttribute('id') || '') ?? order.length))
  }

  // Headers & Tempo automations
  const masterTrack = child(root, 'MasterTrack')
  const tempoMap = new Map<number, { position: number; bpm: number; linear: boolean }[]>()
  for (const a of parseAutomations(masterTrack)) {
    if (a.type !== 'Tempo') continue
    const bpm = Math.round(parseFloat(a.value.split(/\s+/)[0] || '0'))
    if (bpm >= 1 && bpm <= 1000 && a.position >= 0 && a.position <= 1) {
      const list = tempoMap.get(a.bar) ?? []
      list.push({ position: a.position, bpm, linear: a.linear })
      tempoMap.set(a.bar, list)
    }
  }

  let ts = '4/4'
  let acc = 0
  let mode: 'major' | 'minor' = 'major'
  const headers: Header[] = masterBars.map((mb, mi) => {
    ts = textOf(mb, 'Time', ts)
    const [top, bottom] = ts.split('/')
    const num = top.split('+').reduce((s, x) => s + (parseInt(x, 10) || 0), 0) || 4
    const den = parseInt(bottom, 10) || 4
    const accStr = textOf(findPath(mb, 'Key/AccidentalCount'))
    if (accStr !== '') acc = parseInt(accStr, 10) || 0
    const modeStr = textOf(findPath(mb, 'Key/Mode')).toLowerCase()
    if (modeStr === 'minor' || modeStr === 'major') mode = modeStr

    const h: Header = {
      number: mi + 1,
      timeSignature: { num, den },
      keySignature: FIFTHS_TO_KEY[acc] ?? 'CMajor',
      keyMode: mode,
    }
    const secText = textOf(findPath(mb, 'Section/Text'))
    const secLetter = textOf(findPath(mb, 'Section/Letter'))
    if (secText || secLetter) {
      h.marker = { title: secText || secLetter, color: '#38bdf8' }
    }
    const changes = tempoMap.get(mi)
    if (changes?.length) {
      changes.sort((a, b) => a.position - b.position)
      h.tempoChanges = changes
      const atZero = changes.find(c => c.position === 0)
      if (atZero) h.tempo = atZero.bpm
    }
    const endingsRaw = textOf(mb, 'AlternateEndings').match(/\d+/g)
    if (endingsRaw?.length) {
      h.repeatAlternative = endingsRaw.reduce((mask, n) => {
        const k = parseInt(n, 10)
        return k >= 1 && k <= 8 ? mask | (1 << (k - 1)) : mask
      }, 0)
    }
    const rep = child(mb, 'Repeat')
    if (rep) {
      if (rep.getAttribute('start') === 'true' || rep.getAttribute('start') === '1') h.repeatOpen = true
      if (rep.getAttribute('end') === 'true' || rep.getAttribute('end') === '1') {
        h.repeatClose = Math.max(2, parseInt(rep.getAttribute('count') || '2', 10) || 2)
      }
    }
    return h
  })

  // Templates
  const rhythms = new Map<string, Duration>()
  for (const r of children(child(root, 'Rhythms'), 'Rhythm')) {
    rhythms.set(r.getAttribute('id') || '', parseRhythm(r))
  }
  const noteTemplates = new Map<string, NoteTemplate>()
  for (const n of children(child(root, 'Notes'), 'Note')) {
    noteTemplates.set(n.getAttribute('id') || '', parseNoteTemplate(n))
  }
  const beatTemplates = new Map<string, BeatTemplate>()
  for (const b of children(child(root, 'Beats'), 'Beat')) {
    const rRef = child(b, 'Rhythm')?.getAttribute('ref') || ''
    const duration = rhythms.get(rRef) ?? { value: 4, dotted: false }
    const refs: [string, NoteTemplate][] = []
    for (const nid of textOf(b, 'Notes').split(/\s+/)) {
      if (!nid || nid === '-1') continue
      const nt = noteTemplates.get(nid)
      if (nt) refs.push([nid, nt])
    }
    const velocity = DYNAMICS[textOf(b, 'Dynamic').toUpperCase()] ?? 96
    const extra: Partial<Beat> = {}
    const chord = textOf(b, 'Chord')
    const ftext = textOf(b, 'FreeText')
    const grace = textOf(b, 'GraceNotes')
    if (chord) extra.chord = chord
    if (ftext) extra.text = ftext
    if (grace === 'BeforeBeat' || grace === 'OnBeat') extra.graceNotes = grace
    const lyrics = children(child(b, 'Lyrics'), 'Line').map(l => (l.textContent || textOf(l, 'Text')).trim()).filter(Boolean)
    if (lyrics.length) extra.lyrics = lyrics[0]
    const bProps = propMap(b)
    const fx: Record<string, unknown> = {}
    for (const [tag, key] of [['Slapped', 'slap'], ['Popped', 'pop'], ['Tapped', 'tapping'], ['Vibrato', 'vibrato'], ['VibratoWTremBar', 'vibrato']]) {
      if (enabled(bProps.get(tag)) || enabled(child(b, tag))) fx[key] = true
    }
    if (bProps.has('Brush')) fx.stroke = textOf(bProps.get('Brush'), 'Direction').toLowerCase()
    if (Object.keys(fx).length) extra.effect = fx
    beatTemplates.set(b.getAttribute('id') || '', { duration, refs, velocity, extra })
  }
  const voices = new Map<string, BeatTemplate[]>()
  for (const v of children(child(root, 'Voices'), 'Voice')) {
    const list: BeatTemplate[] = []
    for (const bid of textOf(v, 'Beats').split(/\s+/)) {
      if (!bid || bid === '-1') continue
      const bt = beatTemplates.get(bid)
      if (bt) list.push(bt)
    }
    voices.set(v.getAttribute('id') || '', list)
  }
  const barsMap = new Map<string, { clef: string; vids: string[] }>()
  for (const b of children(child(root, 'Bars'), 'Bar')) {
    barsMap.set(b.getAttribute('id') || '', {
      clef: textOf(b, 'Clef'),
      vids: textOf(b, 'Voices').split(/\s+/).filter(Boolean),
    })
  }
  const rows = masterBars.map(mb => textOf(mb, 'Bars').split(/\s+/).filter(Boolean))

  let beatSeq = 0
  const nextBeatId = () => `b${beatSeq++}`
  let startCol = 0

  const tracks: Track[] = trackEls.map((el, ti) => {
    const name = textOf(el, 'Name', `Track ${ti + 1}`)
    let kind = textOf(findPath(el, 'InstrumentSet/Type'))
    const instRef = (child(el, 'Instrument')?.getAttribute('ref') || '').toLowerCase()
    if (!kind && instRef) {
      if (/(^|-)gtr\d*$/.test(instRef)) kind = 'guitar'
      else if (/(^|-)bass\d*$/.test(instRef)) kind = 'bass'
      else if (instRef === 'drmkt') kind = 'drumKit'
    }
    const staffEls = children(child(el, 'Staves'), 'Staff')
    const staves = (staffEls.length ? staffEls : [el]).map(st => findPropTuning(st))
    const shared = child(el, 'Properties') ? findPropTuning(el) : null
    if (shared) {
      for (const s of staves) if (!s.tuning.length) s.tuning = [...shared.tuning]
    }
    const first = staves[0]
    let tuning = [...first.tuning]
    const arts = new Map<number, number>()
    findAllByName(el, 'Articulation').forEach((art, i) => {
      const out = textOf(art, 'OutputMidiNumber')
      if (/^\d+$/.test(out)) arts.set(parseInt(art.getAttribute('id') || String(i), 10), parseInt(out, 10))
    })
    const chRaw = textOf(findPath(el, 'MidiConnection/PrimaryChannel')) ||
      textOf(findPath(el, 'GeneralMidi/PrimaryChannel')) || textOf(el, 'PrimaryChannel')
    const gm = child(el, 'GeneralMidi')
    const isPerc = ['drumkit', 'drums', 'percussion'].includes(kind.toLowerCase()) ||
      chRaw === '9' || gm?.getAttribute('table') === 'Percussion' ||
      /drum|percussion|架子鼓/i.test(name) || (!kind && arts.size > 0 && !tuning.some(Boolean))
    const progRaw = textOf(findPath(el, 'Sounds/Sound/MIDI/Program')) || textOf(findPath(el, 'GeneralMidi/Program'))
    let fretted: boolean
    if (kind) {
      fretted = /guitar|^bass$|electricbass|acousticbass|banjo|ukulele|mandolin|lute|sitar|bouzouki|oud/i.test(kind)
    } else if (progRaw) {
      const pn = parseInt(progRaw, 10)
      fretted = (pn >= 24 && pn <= 39) || pn === 104 || pn === 105
    } else {
      fretted = !/vocal|piano|synth|keyboard|violin|cello|钢琴|键盘|人声/i.test(name)
    }
    if (isPerc || !tuning.some(Boolean) || !fretted) tuning = []

    const clef = defaultClefForTuning(tuning, isPerc)
    const colorParts = textOf(el, 'Color').split(/\s+/).filter(Boolean).map(Number)
    const color = colorParts.length >= 3 && colorParts.slice(0, 3).every(Number.isFinite)
      ? '#' + colorParts.slice(0, 3).map(v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('')
      : TRACK_COLORS[ti % TRACK_COLORS.length]
    const strip = findPath(el, 'RSE/ChannelStrip')
    const params = textOf(strip, 'Parameters').split(/\s+/).filter(Boolean)
    const rawPan = textOf(findPath(el, 'GeneralMidi/Pan')) || textOf(el, 'Pan')
    const rawVol = textOf(findPath(el, 'GeneralMidi/Volume')) || textOf(el, 'Volume')
    const pan = rawPan ? Math.round(parseFloat(rawPan)) : Math.round((params.length > 11 ? parseFloat(params[11]) : 0.5) * 127)
    const volume = rawVol ? Math.round(parseFloat(rawVol)) : Math.round((params.length > 12 ? parseFloat(params[12]) : 100 / 127) * 127)
    const state = textOf(el, 'PlaybackState')
    const transposition = (parseInt(textOf(findPath(el, 'Transpose/Octave'), '', '0'), 10) || 0) * 12 +
      (parseInt(textOf(findPath(el, 'Transpose/Chromatic'), '', '0'), 10) || 0)

    const prevByLane = new Map<string, Map<number, Note>>()
    const measures = rows.map((row, mi) => {
      const lanes: Beat[][] = []
      for (let si = 0; si < staves.length; si++) {
        const barId = row[startCol + si]
        if (!barId || barId === '-1') continue
        const barInfo = barsMap.get(barId)
        if (!barInfo) continue
        barInfo.vids.forEach((vid, vi) => {
          if (vid === '-1') return
          const bList = voices.get(vid)
          if (!bList) return
          const laneKey = `${si},${vi}`
          let prior = prevByLane.get(laneKey)
          if (!prior) { prior = new Map(); prevByLane.set(laneKey, prior) }
          const lane: Beat[] = bList.map(bt => {
            const notes: Note[] = bt.refs.map(([, src], ni) => {
              let midi = src.midi
              let fret = src.fret
              let str = ni + 1
              if (tuning.length && src.string !== undefined) {
                str = tuning.length - src.string
                if (str >= 1 && str <= tuning.length && fret !== undefined && fret >= 0) {
                  midi = tuning[str - 1] + fret + first.capo
                }
              }
              const old = prior!.get(str)
              if (isPerc && midi === undefined) {
                midi = (fret !== undefined && fret >= 0 ? fret : undefined) ??
                  (src.articulation !== undefined ? arts.get(src.articulation) ?? src.articulation : 36)
              } else if (midi === undefined) {
                midi = src.concert ?? (src.transposed !== undefined ? src.transposed + transposition : undefined) ??
                  (!tuning.length ? fret : undefined)
              }
              if (src.type === 'tie' && old && (midi === undefined || (tuning.length && (fret === undefined || fret < 0)))) {
                fret = old.fret
                midi = old.midi
              }
              const safeMidi = Math.max(0, Math.min(127, midi ?? 60))
              if (!tuning.length) fret = safeMidi
              else if (fret === undefined || fret < 0) fret = Math.max(0, safeMidi - (tuning[str - 1] ?? 0) - first.capo)
              const fx: NoteEffect = { ...src.effect }
              if (fx.hopoDestination && old) {
                old.effect = { ...old.effect, hammer: true }
              }
              const note: Note = {
                string: Math.max(1, str),
                fret: Math.max(0, fret ?? 0),
                midi: safeMidi,
                velocity: bt.velocity,
                type: src.type,
              }
              if (Object.keys(fx).length) note.effect = fx
              if (staves.length > 1 || si || vi) { note.staff = si; note.voice = vi }
              prior!.set(note.string, note)
              return note
            })
            return {
              id: nextBeatId(),
              duration: { ...bt.duration },
              isRest: notes.length === 0,
              notes,
              ...bt.extra,
            }
          })
          lanes.push(lane)
        })
      }
      return { number: mi + 1, beats: combineVoices(lanes, headers[mi].timeSignature ?? { num: 4, den: 4 }, nextBeatId) }
    })
    startCol += staves.length

    return {
      id: uid(),
      name,
      instrument: progRaw ? parseInt(progRaw, 10) : (tuning.length ? (clef === 'bass' ? 33 : 25) : 0),
      channel: chRaw ? parseInt(chRaw, 10) % 16 : (isPerc ? 9 : (ti < 9 ? ti : ti + 1) % 16),
      isPercussion: isPerc,
      clef,
      tuning,
      fretCount: tuning.length ? first.fretCount : 0,
      capo: tuning.length ? first.capo : 0,
      volume: Number.isFinite(volume) ? Math.max(0, Math.min(127, volume)) : 100,
      pan: Number.isFinite(pan) ? Math.max(0, Math.min(127, pan)) : 64,
      color,
      muted: state === 'Mute',
      solo: state === 'Solo',
      measures,
    }
  })

  const scoreEl = child(root, 'Score')
  const firstHeader = headers[0]
  const fallbackTitle = basenameAny(filename || 'Untitled').replace(/\.[^.]+$/, '')
  const backingTrack = await extractBackingTrack(root, zip, headers.length)

  const score: Score = {
    id: uid(),
    meta: {
      title: textOf(scoreEl, 'Title', fallbackTitle),
      subtitle: textOf(scoreEl, 'SubTitle'),
      artist: textOf(scoreEl, 'Artist'),
      album: textOf(scoreEl, 'Album'),
      tempo: firstHeader.tempo ?? 120,
      keySignature: firstHeader.keySignature ?? 'CMajor',
      keyMode: firstHeader.keyMode ?? 'major',
      timeSignature: firstHeader.timeSignature ?? { num: 4, den: 4 },
      encoding: 'utf-8',
    },
    measures: headers,
    tracks,
  }
  if (backingTrack) score.backingTrack = backingTrack
  return score
}

export async function readGp7Offline(buffer: ArrayBuffer, filename = ''): Promise<Score> {
  const zip = new OfflineZip(buffer)
  const entry = zip.find(SCORE_ENTRY)
  if (!entry) throw new Error('无效的 Guitar Pro 7/8 (.gp) 文件：缺少 Content/score.gpif')
  if (entry.uncompressedSize > 64 * 1024 * 1024) throw new Error('GPIF XML 超过 64 MB 上限')
  const xmlBytes = await zip.readBytes(entry)
  return parseGpifXml(xmlBytes, filename, zip)
}
