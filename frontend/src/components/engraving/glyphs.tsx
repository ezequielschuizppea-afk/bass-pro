import type { Accidental, Staff } from './pitch'

export const ink = 'var(--score-ink, #202634)'
export const paper = 'var(--score-bg, #fff)'
export const line = 'var(--score-line, #8993a3)'
export const muted = 'var(--score-muted, #606b7e)'
export const accent = 'var(--score-accent, #007f78)'
export const serif = 'Georgia, Cambria, "Times New Roman", serif'
export const repeat = (count: number) => Array.from({ length: count }, (_, i) => i)

const clefNames: Record<string, string> = {
  bass: '低音谱号', percussion: '打击乐谱号', alto: '中音谱号', tenor: '次中音谱号',
  treble: '高音谱号', treble_8vb: '低八度高音谱号',
}

// Use paths for music symbols. Many Windows fonts omit the musical Unicode block.
export function Clef({ x, y, staff }: {x: number; y: number; staff: Staff}) {
  const { clef, octave } = staff
  return <g transform={`translate(${x} ${y})`} aria-label={clefNames[clef] || '谱号'}>
    {clef === 'bass' ? <>
      <path d="M2 10C2 -4 24 -5 24 10C24 22 12 30 0 35L0 34C11 28 18 21 18 9C18 0 8 -1 4 7C9 3 14 10 10 14C7 17 2 15 2 10Z"/>
      <circle cx={28} cy={5} r={1.9}/><circle cx={28} cy={15} r={1.9}/>
    </> : clef === 'percussion' ? <path d="M8 9h5v22H8zM18 9h5v22h-5z"/> :
      clef === 'alto' || clef === 'tenor' ?
        <path transform={clef === 'tenor' ? 'translate(0 -10)' : undefined}
          d="M2 0H7V40H2ZM9 0H10V40H9ZM11 20Q16 17 16 11C19 22 24 16 24 9C24 1 19 0 17 3C22 5 17 11 14 6C12 0 28 -5 29 8Q30 20 19 20Q30 20 29 32C28 45 12 40 14 34C17 29 22 35 17 37C19 40 24 39 24 31C24 24 19 18 16 29Q16 23 11 20Z"/> :
        <g transform="translate(1 0)">
          <path d="M13 36C-1 32 10 14 22 21C35 29 24 51 7 41C-1 37 -2 26 5 18C12 10 25 -1 18 -11C13 -8 12 0 13 6C10 0 12 -10 18 -14C29 -2 20 8 11 17C3 25 -1 36 11 41C23 46 29 30 20 25C12 21 6 31 13 36Z"/>
          <path d="M12 1L20 48C22 63 4 60 7 51C9 46 16 49 14 53C13 55 11 55 10 55C14 59 20 56 19 49L11 3Z"/>
        </g>}
    {octave && <text x={clef === 'bass' ? 11 : 14} y={clef === 'bass' ? 51 : 68}
      fontFamily={serif} fontSize={10} fontWeight="bold" textAnchor="middle">8</text>}
  </g>
}

export function Sign({ x, y, value, size = 1 }: {x: number; y: number; value: Accidental; size?: number}) {
  return <g transform={`translate(${x} ${y}) scale(${size})`} aria-label={['降号', '还原号', '升号'][value + 1]}>
    {value === 1 ? <>
      <path d="M-2 -8V10 M2 -10V8" stroke={ink} strokeWidth={1.05}/>
      <path d="M-4 -2L4 -5V-2.5L-4 .5ZM-4 4L4 1V3.5L-4 6.5Z"/>
    </> : value === -1 ?
      <path fillRule="evenodd" d="M-2.5 -13H-1.2V-2C1.5 -5 5 -4 4 -1Q3 2 -2.5 5ZM-1.2 3Q4 -2 1 -2Q-1 -2 -1.2 0Z"/> :
      <path d="M-3 -9H-2V-3L3 -5V10H2V3L-3 5ZM-2 -.5V2.5L2 1V-2Z" fillRule="evenodd"/>}
  </g>
}

export function Dots({ x, y, count }: {x: number; y: number; count: number}) {
  return <>{repeat(count).map(i => <circle key={i} cx={x + i * 5} cy={y} r={1.6}/>)}</>
}

export function Rest({ x, y, value, dots = 0 }: {x: number; y: number; value: number; dots?: number}) {
  const tails = Math.max(0, Math.round(Math.log2(value)) - 2)
  return <g transform={`translate(${x} ${y})`} aria-label={'1/' + value + ' 休止符'}>
    {value <= 2 ? <rect x={-6} y={value === 1 ? -10 : -5} width={12} height={5}/> :
      value === 4 ? <path d="M-3 -15L5 -5C0 0 1 1 5 6C-1 3 -6 6 0 14C-8 9 -8 1 1 3L-5 -4C0 -10 -2 -11 -4 -14Z"/> :
        <g transform={`translate(0 ${(tails - 1) * 3})`}>
          <path d={`M-2 10L${4 + tails * 2} ${-8 - (tails - 1) * 6}`} stroke={ink} strokeWidth={1.4}/>
          {repeat(tails).map(i => <path key={i} transform={`translate(${2.6 * i} ${-6 * i})`}
            d="M6 -8Q-2 2 -6 -5C-8 -10 0 -11 -1 -5Q1 -4 6 -8Z"/>)}
        </g>}
    <Dots x={10} y={-5} count={dots}/>
  </g>
}

export function Flags({ x, y, up, count }: {x: number; y: number; up: boolean; count: number}) {
  return <g transform={`translate(${x} ${y}) scale(1 ${up ? 1 : -1})`}>
    {repeat(count).map(i => <path key={i} transform={`translate(0 ${i * 5})`}
      d="M-.5 0C3 6 14 9 8 20C11 11 4 10 -.5 6Z"/>)}
  </g>
}
