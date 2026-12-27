import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { MouseEvent } from 'react'
import { flushSync } from 'react-dom'
import type { InputMode, PlayheadStore, Score, Selection, ViewMode } from '../types/score'
import { pitchName } from '../utils/music'
import { paper } from './engraving/glyphs'
import type { Bar, Cell, System } from './engraving/layout'
import { inputMidi } from './engraving/pitch'
import { SystemGraphic } from './engraving/SystemGraphic'
import { createLayoutCache, indexSystems, visibleSystems } from './engraving/window'
import { ScoreCursor, type Viewport } from './engraving/ScoreCursor'

import type {FollowOptions} from '../live/settings'

interface Props {
  followOptions?: FollowOptions
  score: Score
  trackIndex: number
  view: ViewMode
  selection?: Selection
  onSelect?: (selection: Selection, source: InputMode) => void
  onEnterPitch?: (selection: Selection, midi: number) => void
  playhead?: PlayheadStore
  compact?: boolean
  zoom?: number
}

const inBrowser = typeof window !== 'undefined'
const useBeforePaint = inBrowser ? useLayoutEffect : useEffect

// Cache the offset of the first system in the scrolling sheet, including
// title, padding and margins. No client rectangles are read on scroll/ticks.
function useViewport(compact: boolean) {
  const container = useRef<HTMLDivElement>(null)
  const [viewport, setViewport] = useState<Viewport>({
    scroller: null, available: inBrowser ? 0 : compact ? 520 : 900, left: 0, top: 0, width: 0, height: 800,
  })
  useBeforePaint(() => {
    const node = container.current!
    const scroller = node.closest<HTMLElement>('.canvas-scroller, .jianpu-preview')
    if (!scroller) return
    const measure = () => {
      const page = node.getBoundingClientRect(), frame = scroller.getBoundingClientRect()
      const available = Math.floor(page.width)
      if (!available) return
      const left = page.left - frame.left + scroller.scrollLeft - scroller.clientLeft
      const top = page.top - frame.top + scroller.scrollTop - scroller.clientTop
      const width = scroller.clientWidth, height = scroller.clientHeight
      setViewport(old => old.available === available && old.width === width && old.height === height &&
        old.left === left && old.top === top ? old : { scroller, available, left, top, width, height })
    }
    const observer = new ResizeObserver(measure)
    observer.observe(scroller)
    observer.observe(node)
    const title = scroller.querySelector('.sheet-header')
    if (title) observer.observe(title)
    measure()
    return () => observer.disconnect()
  }, [])
  return { container, viewport }
}

function useWindow(offsets: number[], { scroller, top, height }: Viewport) {
  // Retain a position rather than old indices. Switching from a compact
  // vocal part to tall guitar systems must not mount the old, larger range.
  const [scrollTop, setScrollTop] = useState(0)
  const range = visibleSystems(offsets, scrollTop - top, height)
  const [printing, setPrinting] = useState(false)
  useBeforePaint(() => {
    if (!scroller) return
    let previous = range
    const update = () => {
      const y = scroller.scrollTop
      const next = visibleSystems(offsets, y - top, height)
      if (previous.start !== next.start || previous.end !== next.end) {
        previous = next
        setScrollTop(y)
      }
    }
    update()
    scroller.addEventListener('scroll', update, { passive: true })
    return () => scroller.removeEventListener('scroll', update)
  }, [offsets, scroller, top, height])
  useEffect(() => {
    const before = () => flushSync(() => setPrinting(true))
    const after = () => setPrinting(false)
    window.addEventListener('beforeprint', before)
    window.addEventListener('afterprint', after)
    return () => {
      window.removeEventListener('beforeprint', before)
      window.removeEventListener('afterprint', after)
    }
  }, [])
  return printing ? { start: 0, end: offsets.length - 1 } : range
}

export function pointSelection(y: number, row: System, bar: Bar, cell: Cell | undefined, fallback: number) {
  const { layers, tabY, tabBottom, staffY, staff, jpY } = row
  const staffBottom = staffY + Math.max(40, cell?.low ?? 40)
  const jpBoundary = ((layers.tab ? tabBottom : staffBottom) + jpY + (cell?.jpHigh ?? -10)) / 2
  const source: InputMode = layers.jp && ((!layers.tab && !layers.staff) ||
    y >= jpBoundary) ? 'jianpu' :
    layers.tab && (!layers.staff || y >= (tabY + staffBottom) / 2) ? 'tab' : 'staff'
  const distance = (tone: Cell['tones'][number]) => Math.abs(y - (source === 'jianpu' ?
    jpY + tone.jpY : source === 'staff' ? staffY + tone.staffY : tabY + tone.tabY))
  const nearest = cell?.tones.slice().sort((a, b) => distance(a) - distance(b))[0]
  const lane = Math.max(1, Math.min(staff.labels.length, Math.round((y - tabY) / 15) + 1))
  const string = source === 'tab' && staff.clef !== 'percussion' && !staff.pitchLanes ? lane : nearest?.note.string || fallback
  return {
    selection: { measure: bar.index, beat: cell?.index ?? 0, string },
    source,
    midi: inputMidi(y - staffY, staff, bar.key),
  }
}

// These targets and the notation are static while the playhead advances.
// Hit testing in SVG coordinates keeps zoom and high DPI independent.
const HitAreas = memo(function HitAreas({ row }: {row: System}) {
  return <>{row.bars.flatMap((bar, i) => {
    const cells = bar.cells.length ? bar.cells : [undefined]
    return cells.map((cell, index) => {
      const notes = cell?.tones.map(t => pitchName(t.note.midi) + (t.note.unplayable ? '（超出音域）' : '')).join(', ') || '休止'
      const label = [`第 ${bar.index + 1} 小节，第 ${index + 1} 拍，${notes}`, cell?.beat.chord,
        cell?.beat.text, cell?.beat.lyrics, cell?.techniques.join(', ')].filter(Boolean).join(' · ')
      const left = cell?.left ?? bar.start
      const right = index === cells.length - 1 ? bar.end : cell!.right
      return <rect key={bar.index + '-' + index} className="score-beat beat-hover" role="button" aria-label={label}
        x={left} y={row.top} width={right - left} height={row.bottom - row.top}
        rx={3} fill="transparent" data-bar={i} data-beat={index}>
        <title>{label}</title>
      </rect>
    })
  })}</>
})

const SystemRow = memo(function SystemRow({ row, index, scale, top, name, interactive }: {
  row: System; index: number; scale: number; top: number; name: string; interactive: boolean
}) {
  const start = row.bars[0].index, end = row.bars[row.bars.length - 1].index
  return <svg data-system={index} className="score-svg" role={interactive ? 'group' : 'img'}
    aria-label={`${name}，第 ${start + 1}–${end + 1} 小节`}
    aria-keyshortcuts={interactive ? 'ArrowUp ArrowDown ArrowLeft ArrowRight Enter' : undefined}
    style={{ position: 'absolute', left: 0, top, width: row.width * scale, height: row.height * scale,
      breakInside: 'avoid', backgroundColor: paper }}
    viewBox={`0 0 ${row.width} ${row.height}`}>
    <SystemGraphic row={row}/>
    {interactive && <HitAreas row={row}/>}
  </svg>
})

export default function ScoreCanvas({
  score, trackIndex, view, selection, onSelect, onEnterPitch, playhead, compact = false, zoom = 1, followOptions,
}: Props) {
  const { container, viewport } = useViewport(compact)
  // Give short studies a comfortable two-system reading size on wide
  // displays, while preserving normal notation density for longer scores.
  const baseScale = compact ? .9 : score.measures.length <= 4
    ? Math.max(1, Math.min(1.5, viewport.available / 940)) : 1
  // A shallow landscape stage keeps two TAB systems in reading range.
  const stageScale = followOptions && viewport.height < 330 && viewport.width > viewport.height ? .84 : 1
  const scale = Math.max(.5, Math.min(2.5, zoom)) * baseScale * stageScale
  const width = viewport.available && Math.max(240, Math.floor(viewport.available / scale))
  const track = score.tracks[trackIndex]
  const cachedLayout = useMemo(createLayoutCache, [])
  const rows = useMemo(() => width && track ? cachedLayout(score, track, view, width) : [],
    [cachedLayout, score.measures, score.meta.keySignature, score.meta.timeSignature, score.meta.tempo,
      track, view, width])
  // Prepare geometry only, one part per idle slot. Keep initial paint, music
  // playback and large orchestral scores free of speculative work.
  useEffect(() => {
    if (compact || !width || !window.requestIdleCallback || score.tracks.length < 2 ||
        score.tracks.length > 8 || score.measures.length > 256) return
    const pending = score.tracks.filter(t => t !== track)
    let idle: number
    const prepare = () => {
      if (playhead?.getSnapshot()) return
      const next = pending.shift()
      if (next) cachedLayout(score, next, view, width)
      if (pending.length) idle = window.requestIdleCallback(prepare)
    }
    const timer = window.setTimeout(() => { idle = window.requestIdleCallback(prepare) }, 150)
    return () => { clearTimeout(timer); window.cancelIdleCallback(idle) }
  }, [cachedLayout, compact, score, track, view, width, playhead])
  const geometry = useMemo(() => {
    const index = indexSystems(rows, scale)
    if (stageScale < 1) {
      // Trim only the blank bottom margin. Keep the SVG viewBox and hit
      // areas intact, including lyrics and technique marks.
      index.offsets = index.offsets.map((y, i) => y - 12 * scale * i)
      index.height = index.offsets[rows.length]
    }
    return index
  }, [rows, scale, stageScale])
  const { start, end } = useWindow(geometry.offsets, viewport)

  // Event delegation keeps selection and editor callbacks out of row props.
  function interact(event: MouseEvent<HTMLDivElement>) {
    const target = event.target
    if (!(target instanceof SVGRectElement) || target.dataset.bar === undefined) return
    const svg = target.ownerSVGElement
    const matrix = svg?.getScreenCTM()
    if (!svg || !matrix) return
    const row = rows[Number(svg.dataset.system)]
    const local = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse())
    const bar = row.bars[Number(target.dataset.bar)]
    const cell = bar.cells[Number(target.dataset.beat)]
    const hit = pointSelection(local.y, row, bar, cell, selection?.string ?? 1)
    if (event.type === 'click') onSelect?.(hit.selection, hit.source)
    else if (hit.source === 'staff' && !track.isPercussion) onEnterPitch?.(hit.selection, hit.midi)
  }

  return <div ref={container} className={'score-pages' + (compact ? ' compact-score' : '')}
    style={{ userSelect: 'none', position: 'relative', height: geometry.height || undefined, overflowAnchor: 'none' }}
    data-system-count={rows.length} data-window-start={start} data-window-end={end}
    onClick={onSelect ? interact : undefined} onDoubleClick={onEnterPitch ? interact : undefined}
    aria-label={score.meta.title + ' 曲谱'}>
    {width > 0 && !rows.length && <div className="empty">当前音轨暂无小节</div>}
    {/* Reserve horizontal overflow even if the widest system is unmounted. */}
    <div aria-hidden style={{ width: geometry.width, height: 1, position: 'absolute' }}/>
    {rows.slice(start, end).map((row, i) =>
      <SystemRow key={start + i} index={start + i} top={geometry.offsets[start + i]} row={row}
        scale={scale} name={track.name} interactive={!!onSelect}/>)}
    {!compact && <ScoreCursor followOptions={followOptions} geometry={geometry} viewport={viewport} selection={selection} playhead={playhead}/>}
  </div>
}
