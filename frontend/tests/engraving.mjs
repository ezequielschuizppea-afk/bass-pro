import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { buildSync } from 'esbuild'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

// Compile the actual React and layout modules in memory. Keep the same React
// instance as the server renderer so hooks exercise the production component.
const bundle = buildSync({
  stdin: {
    contents: `
      export { default as ScoreCanvas, pointSelection } from './src/components/ScoreCanvas'
      export * from './src/components/engraving/layout'
      export * from './src/components/engraving/pitch'
      export * from './src/components/engraving/window'
      export { SystemGraphic } from './src/components/engraving/SystemGraphic'
    `,
    resolveDir: fileURLToPath(new URL('../', import.meta.url)),
  },
  bundle: true, write: false, platform: 'node', packages: 'external', format: 'cjs', jsx: 'automatic',
})
const module = { exports: {} }
new Function('require', 'module', 'exports', bundle.outputFiles[0].text)(
  createRequire(import.meta.url), module, module.exports)
const { ScoreCanvas, layout, spellNote, keyInfo, staffInfo, inputMidi, pointSelection, SystemGraphic } = module.exports
const { createLayoutCache, indexSystems, visibleSystems } = module.exports
const tuning = [64, 59, 55, 50, 45, 40, 35, 30]
const note = (midi = 60, string = 2, extra = {}) =>
  ({ midi, string, type: 'normal', fret: midi - tuning[string - 1], velocity: 80, ...extra })
const beat = (notes = [], value = 4, duration = {}) =>
  ({ duration: { value, ...duration }, isRest: !notes.length, notes })
const repeat = (n, value) => Array.from({ length: n }, () => beat([note()], value))
const chord = tuning.slice(0, 6).map((pitch, i) => note(pitch, i + 1))
function scoreOf(bars, track = {}) {
  return {
    meta: { title: 'Notation test', artist: '', tempo: 80, keySignature: 'CMajor', timeSignature: { num: 4, den: 4 } },
    measures: bars.map((_, i) => ({ number: i + 1 })),
    tracks: [{ name: 'Test', instrument: 25, clef: 'treble_8vb', tuning: tuning.slice(0, 6),
      isPercussion: false, measures: bars.map((beats, i) => ({ number: i + 1, beats })), ...track }],
  }
}
const rows = (score, view = 'all', width = 820) => layout(score, score.tracks[0], view, width)
const svg = (score, view = 'all') => renderToStaticMarkup(createElement(ScoreCanvas,
  { score, view, trackIndex: 0, onSelect() {}, selection: { measure: 0, beat: 0, string: 1 } }))
const graphic = row => renderToStaticMarkup(createElement(SystemGraphic, { row }))

test('six synchronized SVG views share one selection and one hit target per beat', () => {
  const score = scoreOf([[beat(chord, 1)]])
  for (const view of ['all', 'staff_tab', 'staff', 'tab', 'jianpu', 'staff_jianpu']) {
    const text = svg(score, view)
    for (const [id, layer] of Object.entries({ staff: '五线谱', tab: 'TAB', jianpu: '简谱' })) {
      assert.equal(text.includes('aria-label="' + layer + '"'), view === 'all' || view.includes(id))
    }
    assert.equal(text.match(/data-position="cursor"/g)?.length, 1)
    assert.equal(text.match(/data-beat="0"/g)?.length, 1)
    assert.doesNotMatch(text, /NaN|undefined|Infinity|>\?<|�/)
  }
})

test('TAB hit testing works on all 4–8 strings and staff/Jianpu select individual chord tones', () => {
  for (const count of [4, 5, 6, 7, 8]) {
    const strings = tuning.slice(0, count)
    const score = scoreOf([[beat(strings.map((m, i) => note(m, i + 1)), 1)]], { tuning: strings })
    const [row] = rows(score), [bar] = row.bars, [cell] = bar.cells
    assert.equal(row.staff.labels.length, count)
    assert.equal(row.tabBottom - row.tabY, (count - 1) * 15)
    for (const tone of cell.tones) {
      for (const [source, y] of [['tab', row.tabY + tone.tabY], ['staff', row.staffY + tone.staffY], ['jianpu', row.jpY + tone.jpY]]) {
        const hit = pointSelection(y, row, bar, cell, 1)
        assert.equal(hit.source, source)
        assert.equal(hit.selection.string, tone.note.string)
      }
    }
    assert.ok(row.jpY + cell.jpHigh > row.tabBottom)
  }
})

test('pitch spelling respects measure accidentals, key cancellation and transposing bass/guitar', () => {
  const staff = staffInfo(scoreOf([[]]).tracks[0])
  const key = keyInfo('GMajor'), state = new Map()
  const spell = m => spellNote(note(m), key, staff, state)
  assert.equal(spell(65).accidental, 0)
  assert.equal(spell(65).accidental, undefined)
  assert.equal(spell(66).accidental, 1)
  assert.equal(spell(66).accidental, undefined)
  const bass = staffInfo({ ...scoreOf([[]]).tracks[0], clef: 'bass', instrument: 33 })
  assert.equal(inputMidi(40, bass, keyInfo('CMajor')), 31)
  assert.equal(inputMidi(40, staff, keyInfo('CMajor')), 52)
  for (const name of ['FMajorSharp', 'CMajorSharp', 'CMajorFlat', 'GMajorFlat', 'BMajorFlat']) {
    const key = keyInfo(name)
    for (let y = -20; y < 70; y += 5) {
      const midi = inputMidi(y, staff, key)
      const tone = spellNote(note(midi), key, staff, new Map())
      assert.equal(tone.accidental, undefined)
      assert.equal(tone.staffY, y)
    }
  }
})

test('PDF enharmonic spelling survives on a concert-pitch bass staff', () => {
  const cello = staffInfo({ ...scoreOf([[]]).tracks[0], clef: 'bass', instrument: 42 })
  const key = keyInfo('FMajor')
  const printed = spellNote({ ...note(49), staffStep:28 }, key, cello, new Map())
  assert.equal(printed.accidental, 1)
  assert.equal(printed.staffY, 25)
  const edited = spellNote({ ...note(53), staffStep:28 }, key, cello, new Map())
  assert.equal(edited.staffY, 10)
})

test('inherited meter, key, tempo, voltas, rests and escaped rehearsal labels survive SVG output', () => {
  const score = scoreOf([[beat([], 1)], [beat([], 2, { dotted: true })], [beat([], 2, { dotted: true })]])
  Object.assign(score.measures[0], { repeatOpen: true, keySignature: 'FMajorSharp' })
  Object.assign(score.measures[1], { keySignature: 'BMajorFlat', timeSignature: { num: 6, den: 8 },
    tempo: 112, marker: { title: '段落 <A>' }, repeatClose: 3, repeatAlternative: 1 })
  score.measures[2].repeatAlternative = 2
  const bars = rows(score).flatMap(r => r.bars)
  assert.equal(bars[1].cancel.length, 6)
  assert.equal(bars[1].tempo, 112)
  assert.equal(bars[2].tempo, undefined)
  assert.equal(bars[2].key.tonic, 'B♭')
  assert.equal(bars[2].meter.den, 8)
  assert.equal(bars[2].changeTime, false)
  assert.ok(bars.every(b => b.deficit === 0))
  const text = svg(score)
  for (const symbol of ['段落 &lt;A&gt;', '>1.<', '>2.<', '×3', '1=B♭', '1/2 休止符', '1/1 休止符']) {
    assert.ok(text.includes(symbol), symbol)
  }
})

test('simple, compound and asymmetric time group beams by pulse', () => {
  for (const [num, den, expected] of [
    [2, 4, [2, 2]], [3, 4, [2, 2, 2]], [4, 4, [2, 2, 2, 2]], [5, 4, [2, 2, 2, 2, 2]],
    [6, 8, [3, 3]], [7, 8, [2, 2, 3]], [9, 8, [3, 3, 3]], [12, 8, [3, 3, 3, 3]],
  ]) {
    const score = scoreOf([repeat(num * 8 / den, 8)])
    score.meta.timeSignature = { num, den }
    const [bar] = rows(score)[0].bars
    const groups = new Map()
    for (const c of bar.cells) groups.set(c.beams, (groups.get(c.beams) || 0) + 1)
    assert.deepEqual([...groups.values()], expected)
    assert.equal(bar.deficit, 0)
  }
})

test('rests interrupt beams, tuplets stay grouped and double dots count once', () => {
  const triplets = repeat(3, 8)
  triplets.forEach(b => b.duration.tuplet = { enters: 3, times: 2 })
  const score = scoreOf([[...triplets, beat([], 8), beat([note()], 8),
    beat([note()], 4, { dotted: true, doubleDotted: true }), beat([], 16)]])
  const [bar] = rows(score)[0].bars
  assert.deepEqual(bar.cells.map(c => c.beams), [0, 0, 0, -1, -1, -1, -1])
  assert.equal(bar.cells[5].dots, 2)
  assert.equal(bar.deficit, 0)
  assert.match(svg(score), />3<\/text>/)
})

test('movable Do shows altered degrees, octave shifts, sustain dashes and aligned lyrics', () => {
  const score = scoreOf([[{ ...beat([note(59)], 2, { dotted: true }), lyrics: '文字' }]], { jianpuBaseOctave: 4 })
  score.measures[0].keySignature = 'BMajorFlat'
  const [row] = rows(score), [cell] = row.bars[0].cells
  assert.equal(cell.tones[0].digit, '2')
  assert.equal(cell.tones[0].jpSign, 'b')
  assert.equal(cell.tones[0].octave, -1)
  assert.equal(cell.sustain, 2)
  assert.ok(row.lyricY > row.jpY + cell.jpLow)
  assert.match(svg(score), /文字/)
})

test('ghost, dead, bend, harmonic, slide, palm mute, tie and hammer-on engraving', () => {
  const notes = [note(64, 1, { type: 'ghost', effect: { palmMute: true, harmonic: 'natural', bend: { semitones: 2 } } }),
    note(59, 2, { type: 'dead', effect: { slide: 'outDown' } })]
  const text = svg(scoreOf([[beat(notes, 1)]]))
  for (const glyph of ['(0)', '>X<', 'P.M.', 'N.H.', '↗full', '向下滑出']) assert.ok(text.includes(glyph), glyph)
  const two = scoreOf([[beat([note(60, 2, { effect: { hammer: true } })], 1)], [beat([note(61)], 1)]])
  const pair = rows(two, 'staff_tab', 240)
  assert.equal(pair.length, 2)
  assert.match(graphic(pair[0]), />H<\/text>/)
  two.tracks[0].measures[1].beats = [beat([note(60, 2, { type: 'tie' })], 1)]
  two.tracks[0].measures[0].beats = [beat([note()], 1)]
  assert.match(svg(two, 'tab'), />\(1\)<\/text>/)
})

test('piano pitch lanes and kit lanes preserve simultaneous notes without string tuning', () => {
  const piano = scoreOf([[beat(chord, 1)]], { clef: 'treble', tuning: [], instrument: 0 })
  const drums = scoreOf([[beat([note(36, 1), note(38, 1), note(42, 1)])]],
    { clef: 'percussion', tuning: [], isPercussion: true })
  for (const score of [piano, drums]) {
    const [row] = rows(score)
    const { tones } = row.bars[0].cells[0]
    assert.equal(new Set(tones.map(t => t.tabY)).size, tones.length)
    assert.ok(tones.every(t => row.tabY + t.tabY <= row.tabBottom))
    assert.doesNotMatch(svg(score), /NaN|undefined/)
  }
  assert.match(svg(piano, 'tab'), />E4<\/text>/)
  assert.match(svg(drums, 'tab'), />HH<\/text>/)
})

test('unplayable chord tones share a warning label without inventing a fret', () => {
  const notes = [note(31, 6, { unplayable: true }), note(35, 6, { unplayable: true })]
  const score = scoreOf([[beat(notes, 1)]])
  const [cell] = rows(score)[0].bars[0].cells
  assert.equal(cell.tabLabels.length, 1)
  assert.equal(cell.tabLabels[0].warning, true)
  assert.match(svg(score), /G1\/B1/)
  assert.match(svg(score), /超出音域/)
})

test('long scores reflow without losing measures, clipping dense events or mutating input', () => {
  const score = scoreOf(Array.from({ length: 85 }, (_, i) => i % 2 ? repeat(16, 16) : [beat([], 1)]))
  const before = JSON.stringify(score)
  for (const width of [240, 640, 1260]) {
    const systems = rows(score, 'all', width)
    assert.deepEqual(systems.flatMap(r => r.bars.map(b => b.index)), score.measures.map((_, i) => i))
    for (const row of systems) for (const bar of row.bars) {
      assert.ok(bar.end <= row.width)
      for (const cell of bar.cells) assert.ok(bar.start <= cell.x && cell.x < cell.end && cell.end < bar.end)
    }
  }
  assert.equal(JSON.stringify(score), before)
})

test('virtual window handles fractional heights, exact edges, overscan and empty pages', () => {
  const offsets = [0, 60.5, 130, 200, 301.25, 432, 640, 750, 872]
  assert.deepEqual(visibleSystems([0], 0, 500), { start: 0, end: 0 })
  assert.deepEqual(visibleSystems(offsets, -40, 100.5, 0), { start: 0, end: 1 })
  assert.deepEqual(visibleSystems(offsets, 60.5, 69.5, 0), { start: 1, end: 2 })
  assert.deepEqual(visibleSystems(offsets, 200, 101.25), { start: 2, end: 5 })
  assert.deepEqual(visibleSystems(offsets, 200, 101.26), { start: 2, end: 6 })
  assert.deepEqual(visibleSystems(offsets, 200, 101.26, 2), { start: 1, end: 7 })
  assert.deepEqual(visibleSystems(offsets, 750, 600), { start: 6, end: 8 })
  assert.deepEqual(visibleSystems(offsets, 872, 600, 0), { start: 8, end: 8 })
})

test('174 bars keep their true scroll height and jump targets with only a window of mounted SVGs', () => {
  const score = scoreOf(Array.from({ length: 174 }, (_, i) => i % 2 ? repeat(16, 16) : [beat(chord, 1)]))
  const systems = rows(score, 'all', 900)
  const index = indexSystems(systems, 1.25)
  let height = 0
  for (const [i, system] of systems.entries()) {
    assert.equal(index.offsets[i], height)
    for (const bar of system.bars) assert.deepEqual(index.measures[bar.index], { system: i, bar })
    height += system.height * 1.25
  }
  assert.equal(index.height, height)
  assert.equal(index.measures[173].system, systems.length - 1)
  const text = svg(score)
  const { end } = visibleSystems(indexSystems(systems, 1).offsets, 0, 800)
  assert.equal(text.match(/class="score-svg"/g).length, end)
  assert.ok(end < systems.length / 4)
  assert.match(text, /第 1 小节，第 1 拍/)
  assert.doesNotMatch(text, /第 174 小节，第 1 拍/)
})

test('switches reuse previously viewed parts until notation or layout inputs change', () => {
  const score = scoreOf([repeat(8, 8)])
  score.tracks = Array.from({ length: 6 }, (_, i) => ({ ...structuredClone(score.tracks[0]), id: 'p' + i }))
  const cached = createLayoutCache()
  const parts = score.tracks.map(t => cached(score, t, 'staff_tab', 900))
  const part = { ...score.tracks[4], volume: 35, muted: true }
  const rename = { ...score, meta: { ...score.meta, title: 'Renamed' } }
  assert.equal(cached(rename, part, 'staff_tab', 900), parts[4])
  assert.equal(cached(score, score.tracks[0], 'staff_tab', 900), parts[0])
  const edit = { ...part, measures: structuredClone(part.measures) }
  assert.notEqual(cached(score, edit, 'staff_tab', 900), parts[4])
  assert.equal(cached(score, score.tracks[0], 'staff_tab', 900), parts[0])
  const updated = { ...score, measures: [{ ...score.measures[0], tempo: 96 }] }
  assert.equal(cached(updated, part, 'staff_tab', 900)[0].bars[0].tempo, 96)
  assert.equal(cached(updated, part, 'staff', 720)[0].width, 720)
  assert.equal(cached(updated, part, 'staff', 720)[0].layers.tab, false)
})

test('non-fretted parts use staff by default, grace notes are unmetered and inner tempos are engraved', () => {
  const grace = { ...beat([note()], 16), graceNotes: 'BeforeBeat' }
  const score = scoreOf([[grace, ...repeat(8, 8)]], { tuning: [], clef: 'treble', instrument: 40 })
  score.measures[0].tempoChanges = [{ position: .5, bpm: 118, linear: true }]
  const [row] = rows(score, 'staff_tab'), [bar] = row.bars
  assert.equal(row.layers.tab, false)
  assert.equal(bar.deficit, 0)
  assert.equal(bar.cells[0].beams, -1)
  assert.equal(bar.cells[5].captions[0], '♩ 118 →')
  assert.match(graphic(row), /拍前倚音/)
  assert.match(svg(score, 'tab'), />C4<\/text>/)
})

test('a merged staff tie follows its own voice through a change of display lane', () => {
  const shared = { staff: 1, voice: 2 }
  const before = beat([note(60, 1, shared)], 2)
  const after = beat([note(59, 1), note(60, 2, { ...shared, type: 'tie', continuation: true })], 2)
  const score = scoreOf([[before, after]], { tuning: [], clef: 'treble', instrument: 0 })
  assert.match(svg(score, 'staff'), /aria-label="延音线"/)
  after.notes[1].voice = 1
  assert.doesNotMatch(svg(score, 'staff'), /aria-label="延音线"/)
})
