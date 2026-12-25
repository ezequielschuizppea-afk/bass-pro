import { memo } from 'react'
import type { Bar, Cell, System } from './layout'
import { maxText, signatures, textWidth } from './layout'
import { flatSteps, sharpSteps } from './pitch'
import { Clef, Sign, accent, ink, line, muted, paper, repeat, serif } from './glyphs'
import { Notation } from './Notation'

function Ruling({ row }: {row: System}) {
  const { staff, layers, staffY, tabY, width } = row
  const labels = staff.labels
  const x = 5
  return <>
    {layers.staff && <>
      <path d={repeat(5).map(i => `M${x} ${staffY + i * 10}H${width - 5}`).join('')} stroke={line} strokeWidth={.9}/>
      <Clef x={x + 2} y={staffY} staff={staff}/>
    </>}
    {layers.tab && <>
      <path d={labels.map((_, i) => `M${x + 38} ${tabY + i * 15}H${width - 5}`).join('')}
        stroke={line} strokeWidth={.9}/>
      {labels.map((s, i) => s && <text key={i} x={x + 32} y={tabY + i * 15 + 3.5}
        fontSize={s.length > 3 ? 8 : 10} textAnchor="end" fill={muted}>{s}</text>)}
      {labels.length > 1 && [...(staff.clef === 'percussion' ? 'KIT' : staff.pitchLanes ? 'KEY' : 'TAB')].map((char, i) =>
        <text key={i} x={x + 3} y={(row.tabBottom + tabY) / 2 + 4 + (i - 1) * 12}
          fontSize={12} fontWeight={800} fill={muted}>{char}</text>)}
    </>}
    {layers.staff && <path d={`M${x} ${staffY}v40`} stroke={ink}/>}
    {layers.tab && <path d={`M${x + 38} ${tabY}V${row.tabBottom}`} stroke={ink}/>}
  </>
}

function Prefix({ row, bar, first }: {row: System; bar: Bar; first: boolean}) {
  const { staff, layers } = row
  const { showKey, fifths, cancel, time, keyX, timeX } = signatures(bar, first, layers, staff)
  const steps = fifths < 0 ? flatSteps : sharpSteps
  const signs = [...cancel, ...steps.slice(0, Math.abs(fifths))]
  const height = (row.tabBottom + row.tabY) / 2
  const center = bar.x + timeX + (Math.max(bar.meter.num, bar.meter.den) >= 10 ? 16 : 11)
  const meter = (y: number) => <g fontFamily={serif} textAnchor="middle" fontWeight={900} fontSize={24}>
    <text x={center} y={y - 1}>{bar.meter.num}</text>
    <text x={center} y={y + 18}>{bar.meter.den}</text>
  </g>
  return <>
    {signs.map((pos, i) => <Sign key={i} x={bar.x + keyX + 4 + i * 9} y={row.staffY + (pos + staff.keyShift) * 5}
      value={i < cancel.length ? 0 : fifths < 0 ? -1 : 1}/>)}
    {time && layers.staff && meter(row.staffY + 20)}
    {!layers.staff && !layers.jp && showKey && staff.clef !== 'percussion' && <g>
      <rect x={bar.x + keyX} y={height - 9} width={30} height={18} fill={paper}/>
      <text x={bar.x + keyX + 15} y={height + 4} fontSize={12} fontWeight={650} textAnchor="middle">{bar.key.tonic}</text>
    </g>}
    {time && layers.tab && !layers.staff && <>
      <rect x={center - 12} y={height - 19} width={24} height={38} fill={paper}/>{meter(height)}
    </>}
    {layers.jp && <>
      {showKey && <text x={bar.x + (first ? 0 : keyX)} y={row.jpY + 4} fill={muted} fontSize={12} fontWeight={650}>
        {staff.clef === 'percussion' ? 'KIT' : '1=' + bar.key.tonic}
      </text>}
      {time && <text x={center} y={row.jpY + 4} fontWeight={650} fontSize={12} textAnchor="middle">
        {bar.meter.num}/{bar.meter.den}
      </text>}
    </>}
  </>
}

function BarLines({ row, bar, first, last }: {row: System; bar: Bar; first: boolean; last: boolean}) {
  const { layers, staffY, tabY, tabBottom, jpY } = row
  const close = !!bar.header.repeatClose
  const lines: [number, number][] = []
  if (layers.staff) lines.push([staffY, staffY + 40])
  if (layers.tab) lines.push([tabY, Math.max(tabBottom, tabY + 10)])
  if (layers.jp) lines.push([jpY - 13, jpY + 13])
  const repeatMark = (x: number, y: number, end: number, direction: number) =>
    <g transform={`translate(${x} ${y}) scale(${direction} 1)`}>
      <rect width={3.7} height={end - y}/>
      <path d={`M7 0V${end - y}`} stroke={ink}/>
      <circle cx={11.5} cy={(end - y) / 2 - 5} r={1.75}/>
      <circle cx={11.5} cy={(end - y) / 2 + 5} r={1.75}/>
    </g>
  return <>{lines.map(([y, end], i) => <g key={i}>
    {bar.header.repeatOpen && repeatMark(bar.x + (first ? 38 : 0), y, end, 1)}
    {close ? repeatMark(bar.end, y, end, -1) : <>
      <path d={`M${last ? bar.end - 7 : bar.end} ${y}V${end}`} stroke={ink} strokeWidth={1.1}/>
      {last && <rect x={bar.end - 4} y={y} width={4} height={end - y}/>}
    </>}
  </g>)}</>
}

function Header({ row, bar }: {row: System; bar: Bar}) {
  const marker = bar.header.marker?.title || ''
  const label = maxText(marker, 14)
  const width = textWidth(label, 11) + 16
  const number = String(bar.header.number || bar.index + 1)
  const markerX = bar.x + 10 + number.length * 7
  const tempoX = Math.max(markerX + (label ? width + 9 : 1), bar.start)
  const volta = bar.header.repeatAlternative
  const endings = repeat(8).filter(n => (volta || 0) & (1 << n)).map(n => (n + 1) + '.').join(' ')
  const discrepancy = Math.abs(bar.deficit) > 1e-4
  return <g fontSize={11}>
    <text x={bar.x + 1} y={18} fill={muted} fontWeight={600}>{number}</text>
    {marker && <g transform={`translate(${markerX} 4)`}>
      <rect width={width} height={19} rx={3} fill={accent} fillOpacity={.09} stroke={accent} strokeOpacity={.5}/>
      <text x={8} y={13.5} fontWeight={700} fill={accent}><title>{marker}</title>{label}</text>
    </g>}
    {!!bar.tempo && <g transform={`translate(${tempoX} 16)`}>
      <ellipse rx={3.6} ry={2.55} transform="rotate(-24)"/>
      <path d="M3 0v-11" stroke={ink} strokeWidth={1.2}/>
      <text x={7} y={2} fontWeight={700}>= {bar.tempo}</text>
    </g>}
    {(bar.header.repeatClose || 0) > 2 && <text x={bar.end - 16} y={18} textAnchor="end">×{bar.header.repeatClose}</text>}
    {discrepancy && <circle cx={bar.end - 7} cy={14} r={3.5} fill="#b66909" pointerEvents="all">
      <title>{'本小节时值' + (bar.deficit > 0 ? '超出' : '还差') + ' ' + Math.abs(bar.deficit).toFixed(3) + ' 个四分音符'}</title>
    </circle>}
    {endings && <g transform={`translate(${bar.x} ${row.voltaY})`}>
      <path d={`M0 12V0H${bar.end - bar.x - 1}${bar.header.repeatClose ? 'v12' : ''}`} stroke={ink} fill="none"/>
      <text x={5} y={12} fontWeight={700}>{endings}</text>
    </g>}
  </g>
}

function Arc({ x1, y1, x2, y2, below = false, label }: {
  x1: number; y1: number; x2: number; y2: number; below?: boolean; label?: string
}) {
  if (x2 - x1 < 3) return null
  const mid = (x1 + x2) / 2, height = Math.min(17, 6 + (x2 - x1) * .13)
  const offset = (below ? 1 : -1) * height
  return <>
    <path d={`M${x1} ${y1}Q${mid} ${(y1 + y2) / 2 + offset} ${x2} ${y2}Q${mid} ${(y1 + y2) / 2 + offset * .7} ${x1} ${y1}`}/>
    {label && <text textAnchor="middle" x={mid} y={(y1 + y2) / 2 - height / 2 - 2} fontWeight={700} fontSize={9}>{label}</text>}
  </>
}

// GP ties belong to their destination note. Hammer-ons, pull-offs and slides
// belong to the source. Split connections at system edges on both rows.
function Connections({ row, a, b, edge }: {row: System; a: Cell; b: Cell; edge?: 'in' | 'out'}) {
  const { layers } = row
  const incoming = edge === 'in', outgoing = edge === 'out'
  const x1 = incoming ? row.bars[0].start - 3 : a.x
  const x2 = outgoing ? row.width - 6 : b.x
  let tabArc = false, jpArc = false
  return <>{a.tones.map((from, i) => {
    const effect = from.note.effect
    const samePart = (t: typeof from) => (t.note.staff ?? 0) === (from.note.staff ?? 0) &&
      (t.note.voice ?? 0) === (from.note.voice ?? 0)
    // A merged keyboard chord can reshuffle its pitch lanes as voices
    // enter and leave. Tie to the same voice/pitch, not the same display row.
    const to = b.tones.find(t => samePart(t) && (row.staff.pitchLanes || row.staff.clef === 'percussion'
      ? t.note.midi === from.note.midi : t.note.string === from.note.string)) ??
      (a.tones.length === 1 && b.tones.length === 1 && samePart(b.tones[0]) ? b.tones[0] : undefined)
    if (!to) return null
    const tie = to.note.type === 'tie' && to.note.midi === from.note.midi
    const slur = effect?.hammer || effect?.slur || effect?.slide === 'legato'
    const slide = effect?.slide === 'legato' || effect?.slide === 'shift'
    if (!tie && !slur && !slide) return null
    const below = a.tones.length > 1 ? i < a.tones.length / 2 : a.up
    const y1 = row.staffY + (incoming ? to : from).staffY
    const y2 = row.staffY + (outgoing ? from : to).staffY
    const arc = below ? 6 : -6
    const drawTab = (tie || slur) && !tabArc
    const drawJp = (tie || slur) && !jpArc
    tabArc ||= drawTab
    jpArc ||= drawJp
    const tabLeft = x1 + (incoming ? 0 : a.tabHalf), tabRight = x2 - (outgoing ? 0 : b.tabHalf)
    const direction = from.note.midi < to.note.midi ? 1 : -1
    return <g key={i} aria-label={tie ? '延音线' : slur ? '连奏线' : '滑音'}>
      {layers.staff && (tie || slur) && <Arc x1={x1 + 3} x2={x2 - 3} y1={y1 + arc} y2={y2 + arc} below={below}/>}
      {layers.staff && !!slide && !layers.tab &&
        <path d={`M${x1 + 7} ${y1 + 2 * direction}L${x2 - 7} ${y2 - 2 * direction}`} stroke={ink} strokeWidth={1.25}/>}
      {layers.tab && !!slide && tabRight > tabLeft &&
        <path d={`M${tabLeft} ${row.tabY + from.tabY + 4 * direction}L${tabRight} ${row.tabY + to.tabY - 4 * direction}`}
          stroke={ink} strokeWidth={1.4}/>}
      {layers.tab && drawTab && <Arc x1={x1} x2={x2} y1={row.tabY - 8} y2={row.tabY - 8}
        label={effect?.hammer && !incoming ? direction > 0 ? 'H' : 'P' : undefined}/>}
      {layers.jp && drawJp && <Arc x1={x1} x2={x2} y1={row.jpY + (incoming ? b : a).jpHigh - 1}
        y2={row.jpY + (outgoing ? a : b).jpHigh - 1}/>}
    </g>
  })}</>
}

function connected(a?: Cell, b?: Cell) {
  return a && b && !a.rest && !b.rest && (b.tones.some(t => t.note.type === 'tie') ||
    a.tones.some(t => t.note.effect?.hammer || t.note.effect?.slur ||
      t.note.effect?.slide === 'legato' || t.note.effect?.slide === 'shift'))
}

const BarGraphic = memo(function BarGraphic({ row, bar, first, last }: {
  row: System; bar: Bar; first: boolean; last: boolean
}) {
  return <>
    <Header row={row} bar={bar}/>
    <BarLines row={row} bar={bar} first={first} last={row.last && last}/>
    <Prefix row={row} bar={bar} first={first}/>
    <Notation bar={bar} row={row}/>
    {first && bar.previous && connected(bar.previous, bar.cells[0]) &&
      <Connections row={row} a={bar.previous} b={bar.cells[0]} edge="in"/>}
    {bar.cells.map((a, index) => {
      const b = bar.cells[index + 1] || bar.next
      if (!b || !connected(a, b)) return null
      return <Connections key={index} row={row} a={a} b={b}
        edge={last && b === bar.next ? 'out' : undefined}/>
    })}
  </>
})

export const SystemGraphic = memo(function SystemGraphic({ row }: {row: System}) {
  return <g fill={ink} pointerEvents="none">
    <Ruling row={row}/>
    {row.bars.map((bar, i) => <BarGraphic key={bar.index} row={row} bar={bar}
      first={!i} last={i === row.bars.length - 1}/>)}
  </g>
})
