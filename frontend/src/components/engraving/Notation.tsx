import { Fragment } from 'react'
import type { Bar, Cell, System } from './layout'
import { maxText } from './layout'
import type { Tone } from './pitch'
import { Dots, Flags, Rest, Sign, ink, muted, paper, repeat } from './glyphs'

function Head({ x, tone, value, grace }: {x: number; tone: Tone; value: number; grace?: string}) {
  const hollow = value <= 2
  return <g transform={`translate(${x + tone.headX} ${tone.staffY})${grace ? ' scale(.72)' : ''}`}
    aria-label={grace ? (grace === 'BeforeBeat' ? '拍前倚音' : '拍上倚音') : undefined}>
    {tone.cross ? <path d="M-4 -4L4 4M-4 4L4 -4" stroke={ink} strokeWidth={1.9}/> :
      tone.note.effect?.harmonic ? <path d="M-5 0L0 -5L5 0L0 5Z" stroke={ink} strokeWidth={1.5} fill={paper}/> :
        value === 1 ? <path fillRule="evenodd" d="M-7 0A7 4.8 0 1 1 7 0A7 4.8 0 1 1 -7 0M-3 -1C-4 -6 3 -4 3 1C4 6 -3 4 -3 -1Z"/> :
          <ellipse rx={hollow ? 4.95 : 5.8} ry={hollow ? 3.2 : 4.25} transform="rotate(-22)"
            fill={hollow ? paper : ink} stroke={hollow ? ink : 'none'} strokeWidth={1.9}/>}
    {tone.ghost && <path d="M-7 -6Q-12 0 -7 6M7 -6Q12 0 7 6" fill="none" stroke={ink}/>}
    {tone.note.midi === 46 && tone.cross && !tone.dead && <circle cy={-10} r={2.5} stroke={ink} fill={paper}/>}
  </g>
}

function StaffBar({ bar }: {bar: Bar}) {
  let ledgers = '', heads = '', crosses = ''
  const marks = []
  for (const { tones, low, high, up, beat, x, rest, dots, index } of bar.cells) {
    const { value } = beat.duration
    if (rest) {
      marks.push(<Rest key={index} x={x} y={20} value={value} dots={dots}/>)
      continue
    }
    let left = x, right = x
    for (const [i, tone] of tones.entries()) {
      const { staffY: y, accidental } = tone
      const cx = x + tone.headX
      left = Math.min(left, cx)
      right = Math.max(right, cx)
      if (accidental !== undefined) {
        marks.push(<Sign key={index + 's' + i} x={x + tone.signX} y={y} value={accidental}/>)
      }
      if (!tone.ghost && !beat.graceNotes && tone.cross && (tone.dead || tone.note.midi !== 46)) {
        crosses += `M${cx - 4} ${y - 4}l8 8m0 -8l-8 8`
      } else if (!tone.ghost && !tone.cross && !tone.note.effect?.harmonic && !beat.graceNotes && value > 2) {
        // Two half-ellipses, with the same radii and -22° tilt as the hollow heads.
        heads += `M${cx - 5.38} ${y + 2.18}a5.8 4.25 -22 1 1 10.76 -4.36a5.8 4.25 -22 1 1 -10.76 4.36Z`
      } else {
        marks.push(<Head key={index + 'n' + i} x={x} tone={tone} value={value} grace={beat.graceNotes}/>)
      }
    }
    for (let y = -10; y >= high; y -= 10) ledgers += `M${left - 9} ${y}H${right + 9}`
    for (let y = 50; y <= low; y += 10) ledgers += `M${left - 9} ${y}H${right + 9}`
    if (dots) for (const y of new Set(tones.map(t => t.staffY % 10 ? t.staffY : t.staffY - 5))) {
      marks.push(<Dots key={index + 'd' + y} x={right + 11} y={y} count={dots}/>)
    }
    const accent = tones.some(t => t.note.effect?.accent)
    const marcato = tones.some(t => t.note.effect?.heavyAccent)
    const staccato = tones.some(t => t.note.effect?.staccato)
    const articulation = up ? low + 10 : high - 10
    if (staccato) marks.push(<circle key={'s' + index} cx={x} cy={articulation} r={1.65}/>)
    if (marcato || accent) marks.push(<path key={'a' + index}
      transform={`translate(${x} ${articulation + (staccato ? up ? 6 : -6 : 0)})`}
      d={marcato ? 'M-4 3L0 -4L4 3' : 'M-5 -3L5 0L-5 3'} fill="none" stroke={ink} strokeWidth={1.45}/>)
  }
  return <>
    {ledgers && <path d={ledgers} stroke={ink} strokeWidth={1.25}/>}
    {heads && <path d={heads}/>}
    {crosses && <path d={crosses} stroke={ink} strokeWidth={1.9}/>}
    {marks}
  </>
}

// Batch the many short line segments and masks into paths per bar. Each
// beat keeps an independent hit target without requiring a DOM node per beam.
function Stems({ bar, tab = false }: {bar: Bar; tab?: boolean}) {
  const endX = (c: Cell) => tab ? c.x : c.x + (c.up ? 1 : -1) * (c.beat.graceNotes ? 3.5 : 5)
  const endY = (c: Cell) => tab ? 0 : c.stemY
  const symbols = []
  let stems = '', beams = ''
  for (const [i, c] of bar.cells.entries()) {
    if (c.rest || c.beat.duration.value === 1) continue
    const prev = bar.cells[i - 1], next = bar.cells[i + 1]
    const up = !tab && c.up
    const start = tab ? (c.beat.duration.value === 2 ? -10 : -19) : up ? c.low : c.high
    const x = endX(c), y = endY(c)
    stems += `M${x} ${start}V${y}`
    if (c.beat.graceNotes === 'BeforeBeat') stems += `M${x - 5} ${y + (up ? 17 : -8)}l11 -8`
    if (tab && c.dots) symbols.push(<Dots key={'d' + i} x={x + 5} y={-14} count={c.dots}/>)
    if (c.beams < 0) {
      if (c.flags) symbols.push(<Flags key={i} x={x} y={y} up={up} count={c.flags}/>)
      continue
    }
    const forward = c.beams === next?.beams, back = c.beams === prev?.beams
    for (let level = 0; level < c.flags; level++) {
      // Secondary beam hooks point inward, parallel to the primary beam.
      const full = forward && next.flags > level
      if (!full && back && prev.flags > level) continue
      const other = full || !back ? next : prev
      const dx = endX(other) - x
      const amount = full ? 1 : Math.min(.42, 10 / Math.max(1, Math.abs(dx)))
      const dy = (endY(other) - y) * amount, side = up ? 1 : -1
      beams += `M${x} ${y + side * level * 5.7}l${dx * amount} ${dy}v${side * 3.8}l${-dx * amount} ${-dy}Z`
    }
  }
  return <>
    {stems && <path d={stems} stroke={ink} strokeWidth={1.35}/>}
    {beams && <path d={beams}/>}
    {symbols}
  </>
}

function TabBar({ bar, row }: {bar: Bar; row: System}) {
  const { tabY, tabBottom } = row
  const labels = []
  let masks = ''
  for (const cell of bar.cells) {
    if (cell.rest) {
      const y = (tabY + tabBottom) / 2
      masks += `M${cell.x - 8} ${y - 12}h16v25h-16Z`
      labels.push(<Rest key={cell.index} x={cell.x} y={y} value={cell.beat.duration.value} dots={cell.dots}/>)
      continue
    }
    for (const [i, t] of cell.tabLabels.entries()) {
      const y = tabY + t.y
      masks += `M${cell.x - t.width / 2} ${y - 6.7}h${t.width}v13.4h${-t.width}Z`
      labels.push(<text key={cell.index + '/' + i} x={cell.x} y={y + 4.7}
        fontSize={cell.beat.graceNotes ? 10 : undefined}
        fill={t.warning ? '#ad4f0d' : t.tied ? muted : undefined}>{t.text}</text>)
    }
  }
  return <g aria-label="TAB" fontSize={13.5} fontWeight={650} textAnchor="middle">
    {masks && <path d={masks} fill={paper}/>}
    {labels}
  </g>
}

const slideLabels: Record<string, string> = {
  inAbove: '从高音滑入', inBelow: '从低音滑入', outDown: '向下滑出', outUp: '向上滑出',
  legato: '连奏滑音', shift: '换把滑音',
}

function SlideEnds({ cell, next, row }: {cell: Cell; next?: Cell; row: System}) {
  if (!row.layers.tab && !row.layers.staff) return null
  return <>{cell.tones.map((t, i) => {
    const slide = t.note.effect?.slide
    if (!slide) return null
    const fromOutside = slide === 'inAbove' || slide === 'inBelow'
    const toOutside = slide === 'outDown' || slide === 'outUp'
    if (!fromOutside && !toOutside && next?.tones.some(n =>
      n.note.string === t.note.string || next.tones.length === 1 && cell.tones.length === 1)) return null
    const y = row.layers.tab ? row.tabY + t.tabY : row.staffY + t.staffY
    const side = fromOutside ? -1 : 1, direction = slide === 'inBelow' || slide === 'outDown' ? 1 : -1
    const x = cell.x + side * (row.layers.tab ? cell.tabHalf : 7)
    return <path key={i} aria-label={slideLabels[slide] || '滑音'} d={`M${x} ${y}l${side * 9} ${direction * 6}`} stroke={ink} strokeWidth={1.5}/>
  })}</>
}

function JianpuBeat({ cell, prev, next }: {cell: Cell; prev?: Cell; next?: Cell}) {
  const { tones, flags, x, dots, sustain, rest } = cell
  const perBeat = (cell.end - x) / (sustain + 1)
  const longValue = cell.beat.duration.value <= 2
  const dotCount = longValue ? (cell.beat.duration.value === 2 && dots === 2 ? 1 : 0) : dots
  return <g textAnchor="middle" fontWeight={600} fontSize={16}>
    {rest ? <text x={x} y={5.5}>0</text> : tones.map((t, i) => {
      const y = t.jpY
      return <g key={i}>
        {t.jpSign && <Sign x={x - 8} y={y - 3} size={.68} value={t.jpSign === '#' ? 1 : -1}/>}
        <text x={x} y={y + 5.5} fontSize={t.digit.length > 1 ? 12 : 16}>{t.digit}</text>
        {repeat(Math.abs(t.octave)).map(j => <circle key={j} cx={x} r={1.48}
          cy={t.octave > 0 ? y - 10 - j * 4 : y + 10 + j * 4 + (!i ? flags * 3 : 0)}/>)}
      </g>
    })}
    <Dots x={x + 9 + perBeat * sustain} y={0} count={dotCount}/>
    {repeat(sustain).map(i => {
      const sx = x + (i + 1) * perBeat
      return rest ? <text key={i} x={sx} y={5.5}>0</text> :
        <line key={i} x1={sx - 5} x2={sx + 5} y1={0} y2={0} stroke={ink} strokeWidth={1.6}/>
    })}
    {repeat(flags).map(level => {
      const from = prev && prev.group === cell.group && prev.flags > level ? (prev.x + x) / 2 : x - 7
      const to = next && next.group === cell.group && next.flags > level ? (next.x + x) / 2 : x + 7 + dots * 4
      return <path key={level} d={`M${from} ${9 + level * 3}H${to}`} stroke={ink} strokeWidth={1.5}/>
    })}
  </g>
}

function Tuplet({ bar, i, y }: {bar: Bar; i: number; y: number}) {
  const cell = bar.cells[i]
  if (cell.tuple !== i) return null
  const count = cell.beat.duration.tuplet?.enters ?? 3
  let end = i
  while (bar.cells[end + 1]?.tuple === i) end++
  const left = cell.x - 6, right = bar.cells[end].x + 6, center = (left + right) / 2
  return <g>
    {right - left > 23 && <path d={`M${left} ${y + 2}v-5H${center - 8}M${center + 8} ${y - 3}H${right}v5`}
      stroke={ink} fill="none"/>}
    <text x={center} y={y + 1} textAnchor="middle" fontSize={12} fontStyle="italic" fontWeight="bold">{count}</text>
  </g>
}

function Legend({ cell, row }: {cell: Cell; row: System}) {
  const tags = cell.techniques
  const label = cell.captions.join('  ')
  const lyrics = cell.beat.lyrics
  const wave = tags[0] === 'vibrato' && tags.length === 1
  if (!label && !lyrics && !tags.length) return null
  return <g transform={`translate(${cell.x} 0)`} textAnchor="middle">
    {label && <text y={row.captionY} fontSize={12} fontWeight={650}>
      <title>{label}</title>{maxText(label)}</text>}
    {wave ? <path transform={`translate(-10 ${row.techniqueY - 4})`}
      d="M0 0q2 -5 4 0t4 0t4 0t4 0t4 0" fill="none" stroke={ink} strokeWidth={1.4}><title>Vibrato</title></path> :
      !!tags.length && <text y={row.techniqueY} fontSize={10} fontStyle="italic">{tags.join(' ')}</text>}
    {lyrics && <text y={row.lyricY} fontSize={12}><title>{lyrics}</title>{maxText(lyrics)}</text>}
  </g>
}

export function Notation({ bar, row }: {bar: Bar; row: System}) {
  const { staff, tab, jp } = row.layers
  const cells = bar.cells
  return <>
    {staff && <g aria-label="五线谱" transform={`translate(0 ${row.staffY})`}>
      <Stems bar={bar}/>
      <StaffBar bar={bar}/>
    </g>}
    {tab && <TabBar bar={bar} row={row}/>}
    {tab && !staff && <g transform={`translate(0 ${row.tabRhythm})`}><Stems bar={bar} tab/></g>}
    {jp && <g aria-label="简谱" transform={`translate(0 ${row.jpY})`}>
      {cells.map((c, i) => <JianpuBeat key={i} cell={c} prev={cells[i - 1]} next={cells[i + 1]}/>)}
    </g>}
    {cells.map((c, i) => <Fragment key={i}>
      {c.tuple === i && <Tuplet bar={bar} i={i} y={row.tupleY}/>}
      {(!!c.captions.length || !!c.techniques.length || !!c.beat.lyrics) && <Legend cell={c} row={row}/>}
      {c.tones.some(t => t.note.effect?.slide) && <SlideEnds cell={c} next={cells[i + 1] || bar.next} row={row}/>}
    </Fragment>)}
  </>
}
