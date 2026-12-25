// Pure TypeScript offline score & audio loader for Android APK offline mode (no PC required).

import type { BackingTrack, Score } from '../../types/score'
import { uid } from '../../utils/music'
import { readGp7Offline } from './gpif'
import { extractGpxScoreXml } from './gpx'
import { parseGpifXml } from './gpif'
import { detectAudioMime } from './zip'

export function isOfflineOrigin(): boolean {
  return typeof location !== 'undefined' && location.hostname === 'basspro.local'
}

export async function openScoreOffline(file: File): Promise<Score> {
  const ext = (file.name.split('.').pop() || '').toLowerCase()
  if (ext === 'json') {
    const text = await file.text()
    const parsed = JSON.parse(text.replace(/^\uFEFF/, ''))
    if (!parsed || typeof parsed !== 'object' || !Array.isArray(parsed.tracks) || !Array.isArray(parsed.measures)) {
      throw new Error('请选择有效的 Bass Pro JSON 项目文件')
    }
    return parsed as Score
  }
  const buf = await file.arrayBuffer()
  const head = new Uint8Array(buf, 0, Math.min(4, buf.byteLength))
  const isBcf = (head[0] === 0x42 && head[1] === 0x43 && head[2] === 0x46 && (head[3] === 0x5a || head[3] === 0x53))
  const isZip = (head[0] === 0x50 && head[1] === 0x4b)

  if (ext === 'gpx' || isBcf) {
    const xml = extractGpxScoreXml(new Uint8Array(buf))
    return parseGpifXml(xml, file.name, null)
  }
  if (ext === 'gp' || isZip) {
    return readGp7Offline(buf, file.name)
  }
  if (ext === 'gp3' || ext === 'gp4' || ext === 'gp5') {
    throw new Error('离线版暂已支持直接打开 .gp（GP7/8 含内嵌原曲音频）、.gpx（GP6）和 .json 项目；打开 .gp3/.gp4/.gp5 请点击右上角“连接服务”。')
  }
  if (ext === 'pdf') {
    throw new Error('PDF 转 GP5 需要连接电脑端 Bass Pro 服务（点击右上角“连接服务”）。')
  }
  throw new Error('离线版暂不支持此格式，请使用 .gp / .gpx / .json 或连接电脑端。')
}

export async function createLocalAudioOffline(file: File): Promise<BackingTrack> {
  const head = new Uint8Array(await file.slice(0, 32).arrayBuffer())
  const mime = detectAudioMime(head, file.name)
  return {
    id: uid(),
    audioUrl: URL.createObjectURL(file),
    name: file.name,
    originalName: file.name,
    mimeType: mime,
    size: file.size,
    enabled: true,
    muted: false,
    solo: false,
    volume: 100,
    pan: 64,
    framePadding: 0,
    sampleRate: 44100,
    semitones: 0,
    cents: 0,
    syncPoints: [],
    useSyncPoints: false,
    hasAudio: true,
    missing: false,
    source: 'local',
  }
}

export function exportJsonOffline(score: Score): Blob {
  // Strip ephemeral blob: URLs before serializing to JSON.
  const copy = structuredClone(score)
  if (copy.backingTrack?.audioUrl?.startsWith('blob:')) {
    delete copy.backingTrack.audioUrl
    copy.backingTrack.hasAudio = false
    copy.backingTrack.missing = true
  }
  return new Blob([JSON.stringify(copy, null, 2)], { type: 'application/json' })
}
