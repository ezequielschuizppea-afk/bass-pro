import type { Score, Track, ViewMode } from '../../types/score'
import { layout, type Bar, type System } from './layout'

// The editor replaces measures on edits, but mixer changes only replace the
// track wrapper. Cache one layout per recently viewed part, never all zooms
// or undo snapshots. Only the active track is needed for the first paint.
export function createLayoutCache() {
  const parts = new Map<string, { track: Track; rows: System[] }>()
  let previous: { headers: Score['measures']; meta: Score['meta']; view: ViewMode; width: number } | undefined
  return (score: Score, track: Track, view: ViewMode, width: number) => {
    const { measures: headers, meta } = score
    if (!previous || previous.headers !== headers || previous.view !== view || previous.width !== width ||
        previous.meta.tempo !== meta.tempo || previous.meta.keySignature !== meta.keySignature ||
        previous.meta.timeSignature !== meta.timeSignature) {
      parts.clear()
      previous = { headers, meta, view, width }
    }
    const entry = parts.get(track.id)
    const t = entry?.track
    if (entry && t && t.measures === track.measures && t.clef === track.clef &&
        t.instrument === track.instrument && t.tuning === track.tuning &&
        t.isPercussion === track.isPercussion && t.jianpuBaseOctave === track.jianpuBaseOctave) {
      return entry.rows
    }
    const rows = layout(score, track, view, width)
    if (parts.size >= 8 && !entry) parts.delete(parts.keys().next().value!)
    parts.set(track.id, { track, rows })
    return rows
  }
}

// Offsets use CSS pixels, including the final bottom edge. Each system has
// its own height (lyrics, chord stacks, technique labels, ledger lines).
export function indexSystems(rows: System[], scale: number) {
  const offsets = [0]
  const measures: { system: number; bar: Bar }[] = []
  let width = 0
  rows.forEach((row, system) => {
    offsets.push(offsets[system] + row.height * scale)
    width = Math.max(width, row.width * scale)
    for (const bar of row.bars) measures[bar.index] = { system, bar }
  })
  return { rows, scale, offsets, measures, width, height: offsets[rows.length] }
}

export type SystemIndex = ReturnType<typeof indexSystems>

/** Half-open interval of systems intersecting the viewport, with overscan. */
export function visibleSystems(offsets: number[], top: number, height: number, overscan = 1) {
  const count = offsets.length - 1
  if (count < 1 || height <= 0) return { start: 0, end: 0 }
  function bound(y: number, inclusive: boolean) {
    let lo = 0, hi = offsets.length
    while (lo < hi) {
      const mid = (lo + hi) >>> 1
      if (offsets[mid] < y || (inclusive && offsets[mid] === y)) lo = mid + 1
      else hi = mid
    }
    return lo
  }
  const first = bound(top, true) - 1
  const end = bound(top + height, false)
  return { start: Math.max(0, first - overscan), end: Math.min(count, end + overscan) }
}
