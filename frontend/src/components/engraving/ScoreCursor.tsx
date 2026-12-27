import { memo, useEffect, useLayoutEffect, useRef, useSyncExternalStore } from 'react'
import type { PlayheadStore, Selection } from '../../types/score'
import { accent } from './glyphs'
import type { SystemIndex } from './window'

import { LiveFollow } from './LiveFollow'
import type { FollowOptions } from '../../live/settings'
export type { FollowOptions } from '../../live/settings'

export interface Viewport {
  scroller: HTMLElement | null
  available: number
  left: number
  top: number
  width: number
  height: number
}

const silent: PlayheadStore = { subscribe: () => () => {}, getSnapshot: () => null }
const useBeforePaint = typeof window !== 'undefined' ? useLayoutEffect : useEffect
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

function useFollow(viewport: Viewport, playing: boolean, first: boolean, y: number, h: number, x?: number) {
  const { scroller, left, top, width, height } = viewport
  const manualUntil = useRef(0)
  useEffect(() => {
    if (!playing || !scroller) return
    const manual = () => { manualUntil.current = performance.now() + 3000 }
    scroller.addEventListener('wheel', manual, { passive: true })
    scroller.addEventListener('touchmove', manual, { passive: true })
    scroller.addEventListener('pointerdown', manual)
    return () => {
      scroller.removeEventListener('wheel', manual)
      scroller.removeEventListener('touchmove', manual)
      scroller.removeEventListener('pointerdown', manual)
      manualUntil.current = 0
    }
  }, [scroller, playing])

  // For normal-width parts x is omitted. Playback only checks scrolling on
  // crossing a system. Jump directly over long distances to avoid painting
  // every intermediate system when seeking a distant marker or looping.
  useBeforePaint(() => {
    if (!scroller || !h || (playing && manualUntil.current > performance.now())) return
    const sy = scroller.scrollTop, sx = scroller.scrollLeft
    const dy = top + y - sy
    const pad = Math.min(25, Math.max(0, (height - h) / 2))
    const offscreen = dy < pad - 1 || dy + h > height - pad + 1
    const targetY = first ? 0 : offscreen ? Math.max(0, top + y - pad) : sy
    const outside = x !== undefined && (left + x - sx < 12 || left + x - sx > width - 12)
    const targetX = first || x === undefined ? 0 : outside ? Math.max(0, left + x - width / 3) : sx
    if (Math.abs(targetY - sy) < 1 && Math.abs(targetX - sx) < 1) return
    const smooth = !reducedMotion() && Math.abs(targetY - sy) < height
    scroller.scrollTo({ top: targetY, left: targetX, behavior: smooth ? 'smooth' : 'instant' })
  }, [scroller, left, top, width, height, playing, first, x, y, h])
}

// Only this small overlay subscribes to the audio clock. Its coordinates
// come from the same prefix sums and beat metrics as the virtualized rows.
export const ScoreCursor = memo(function ScoreCursor({ geometry, viewport, selection, playhead = silent, followOptions }: {
  followOptions?: FollowOptions
  geometry: SystemIndex; viewport: Viewport; selection?: Selection; playhead?: PlayheadStore
}) {
  const head = useSyncExternalStore(playhead.subscribe, playhead.getSnapshot, playhead.getSnapshot)
  const focus = head || selection
  const { scale, offsets, measures, rows } = geometry
  const location = focus && measures[focus.measure]
  const row = location && rows[location.system]
  const cell = location && focus && location.bar.cells[focus.beat]
  const x = cell?.x ?? (location?.bar.start ?? 0) + 11
  const width = head ? 10 : Math.max(20, (cell?.tabHalf ?? 8) * 2 + 4)
  const height = row ? row.bottom - row.top : 0
  const top = row && location ? offsets[location.system] + row.top * scale : 0
  const wide = row && row.width * scale + viewport.left > viewport.width
  useFollow(followOptions ? { ...viewport, scroller:null } : viewport, !!head, !head && focus?.measure === 0 && focus.beat === 0, top, height * scale,
    wide ? x * scale : undefined)

  const ref = useRef<SVGSVGElement>(null)
  const translate = (left: number) => `translate3d(${(left - width / 2) * scale}px,${top}px,0)`
  const from = translate(x), to = translate(cell?.end ?? location?.bar.end ?? x)
  useBeforePaint(() => {
    if (!head?.durationMs || !ref.current?.animate || reducedMotion()) return
    const motion = ref.current.animate([{ transform: from }, { transform: to }],
      { duration: head.durationMs, delay: -(head.elapsedMs ?? 0), fill: 'forwards', easing: 'linear' })
    return () => motion.cancel()
  }, [head, from, to])

  if (!row || !focus) return null
  const selected = cell?.tones.find(t => t.note.string === selection?.string)
  const string = Math.max(1, Math.min(row.staff.labels.length, selection?.string ?? 1))
  const lane = row.staff.clef === 'percussion' || row.staff.pitchLanes ? selected?.tabY ?? 0 : (string - 1) * 15
  return <>{followOptions && <LiveFollow geometry={geometry} viewport={viewport} focus={focus} head={head}
    options={followOptions} x={x}/>}<svg ref={ref} className="score-cursor" data-position="cursor" data-measure={focus.measure}
    data-cursor-beat={focus.beat} aria-hidden fill={accent} stroke={accent}
    style={{ position: 'absolute', left: 0, top: 0, pointerEvents: 'none', overflow: 'visible',
      width: width * scale, height: height * scale, transform: from, willChange: head ? 'transform' : undefined }}
    viewBox={`${-width / 2} ${row.top} ${width} ${height}`}>
    <rect x={-width / 2} y={row.top} width={width} height={height} fillOpacity={.1} rx={4}
      strokeOpacity={head ? 0 : .4}/>
    {head ? <>
      <path d={`M0 ${row.top}V${row.bottom}`} strokeWidth={1.6}/>
      <path d={`M-4 ${row.top - 3}h8l-4 6Z`}/>
    </> : <>
      {row.layers.tab && <rect x={-width / 2} y={row.tabY + lane - 7.5}
        width={width} height={15} rx={3} fillOpacity={.16} strokeWidth={1.5}/>}
      {cell && selected && row.layers.staff && (!row.layers.tab || cell.tones.length > 1) &&
        <ellipse cx={selected.headX} cy={row.staffY + selected.staffY} rx={9} ry={7} fillOpacity={.12}/>}
      {cell && selected && row.layers.jp && cell.tones.length > 1 &&
        <rect x={-8} y={row.jpY + selected.jpY - 8} width={16} height={16} rx={4} fillOpacity={.12}/>}
    </>}
  </svg></>
})
