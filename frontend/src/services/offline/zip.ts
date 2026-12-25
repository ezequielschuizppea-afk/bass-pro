// Zero-dependency ZIP reader for Guitar Pro 7/8 (.gp) archives.
// Reads the central directory lazily so giant embedded audio files are only
// copied out when requested, using STORE (0) or native DecompressionStream('deflate-raw') (8).

export interface ZipEntry {
  name: string
  method: number
  compressedSize: number
  uncompressedSize: number
  localHeaderOffset: number
}

const EOCD_SIG = 0x06054b50
const CD_SIG = 0x02014b50
const LFH_SIG = 0x04034b50
const UTF8_DECODER = new TextDecoder('utf-8', { fatal: false })

async function inflateRaw(bytes: Uint8Array): Promise<Uint8Array> {
  if (typeof DecompressionStream === 'undefined') {
    throw new Error('当前浏览器/WebView 内核过旧，不支持原生 DEFLATE 解压，请连接电脑端或升级系统 WebView。')
  }
  const ds = new DecompressionStream('deflate-raw')
  const writer = ds.writable.getWriter()
  const copy = new Uint8Array(bytes.byteLength)
  copy.set(bytes)
  void writer.write(copy).then(() => writer.close())
  const buf = await new Response(ds.readable).arrayBuffer()
  return new Uint8Array(buf)
}

export class OfflineZip {
  private view: DataView
  private bytes: Uint8Array
  readonly entries: ZipEntry[] = []

  constructor(buffer: ArrayBuffer) {
    this.bytes = new Uint8Array(buffer)
    this.view = new DataView(buffer)
    this.parseCentralDirectory()
  }

  private parseCentralDirectory(): void {
    const len = this.bytes.byteLength
    const minOffset = Math.max(0, len - 65557)
    let eocd = -1
    for (let i = len - 22; i >= minOffset; i--) {
      if (this.view.getUint32(i, true) === EOCD_SIG) {
        eocd = i
        break
      }
    }
    if (eocd < 0) throw new Error('无效的 .gp 压缩包（找不到 ZIP 目录）')
    const count = this.view.getUint16(eocd + 10, true)
    let offset = this.view.getUint32(eocd + 16, true)
    for (let i = 0; i < count; i++) {
      if (offset + 46 > len || this.view.getUint32(offset, true) !== CD_SIG) {
        throw new Error('无效的 .gp 压缩包目录项')
      }
      const method = this.view.getUint16(offset + 10, true)
      const compressedSize = this.view.getUint32(offset + 20, true)
      const uncompressedSize = this.view.getUint32(offset + 24, true)
      const nameLen = this.view.getUint16(offset + 28, true)
      const extraLen = this.view.getUint16(offset + 30, true)
      const commentLen = this.view.getUint16(offset + 32, true)
      const localHeaderOffset = this.view.getUint32(offset + 42, true)
      const nameBytes = this.bytes.subarray(offset + 46, offset + 46 + nameLen)
      const name = UTF8_DECODER.decode(nameBytes)
      this.entries.push({ name, method, compressedSize, uncompressedSize, localHeaderOffset })
      offset += 46 + nameLen + extraLen + commentLen
    }
  }

  find(name: string): ZipEntry | undefined {
    return this.entries.find(e => e.name === name)
  }

  async readBytes(entry: ZipEntry): Promise<Uint8Array> {
    const lh = entry.localHeaderOffset
    if (lh + 30 > this.bytes.byteLength || this.view.getUint32(lh, true) !== LFH_SIG) {
      throw new Error(`无法读取压缩包文件：${entry.name}`)
    }
    const nameLen = this.view.getUint16(lh + 26, true)
    const extraLen = this.view.getUint16(lh + 28, true)
    const start = lh + 30 + nameLen + extraLen
    const end = start + entry.compressedSize
    if (end > this.bytes.byteLength) {
      throw new Error(`压缩包数据被截断：${entry.name}`)
    }
    const raw = this.bytes.subarray(start, end)
    if (entry.method === 0) return raw
    if (entry.method === 8) return inflateRaw(raw)
    throw new Error(`不支持的 ZIP 压缩方式 (${entry.method})：${entry.name}`)
  }

  async readHead(entry: ZipEntry, maxBytes = 32): Promise<Uint8Array> {
    if (entry.method === 0) {
      const lh = entry.localHeaderOffset
      const nameLen = this.view.getUint16(lh + 26, true)
      const extraLen = this.view.getUint16(lh + 28, true)
      const start = lh + 30 + nameLen + extraLen
      return this.bytes.subarray(start, Math.min(start + entry.compressedSize, start + maxBytes))
    }
    const full = await this.readBytes(entry)
    return full.subarray(0, maxBytes)
  }
}

export function detectAudioMime(head: Uint8Array, filename = ''): string {
  if (head.length >= 4) {
    if (head[0] === 0x66 && head[1] === 0x4c && head[2] === 0x61 && head[3] === 0x43) return 'audio/flac'
    if (head[0] === 0x4f && head[1] === 0x67 && head[2] === 0x67 && head[3] === 0x53) return 'audio/ogg'
    if (head[0] === 0x52 && head[1] === 0x49 && head[2] === 0x46 && head[3] === 0x46 &&
        head.length >= 12 && head[8] === 0x57 && head[9] === 0x41 && head[10] === 0x56 && head[11] === 0x45) return 'audio/wav'
    if (head[0] === 0x1a && head[1] === 0x45 && head[2] === 0xdf && head[3] === 0xa3) return 'audio/webm'
    if (head.length >= 8 && head[4] === 0x66 && head[5] === 0x74 && head[6] === 0x79 && head[7] === 0x70) return 'audio/mp4'
  }
  if (head.length >= 3 && head[0] === 0x49 && head[1] === 0x44 && head[2] === 0x33) return 'audio/mpeg'
  if (head.length >= 2 && head[0] === 0xff && (head[1] & 0xe0) === 0xe0) {
    return (head[1] & 0x06) === 0 ? 'audio/aac' : 'audio/mpeg'
  }
  const low = filename.toLowerCase()
  if (low.endsWith('.flac')) return 'audio/flac'
  if (low.endsWith('.wav')) return 'audio/wav'
  if (low.endsWith('.ogg') || low.endsWith('.oga') || low.endsWith('.opus')) return 'audio/ogg'
  if (low.endsWith('.m4a') || low.endsWith('.mp4')) return 'audio/mp4'
  if (low.endsWith('.aac')) return 'audio/aac'
  if (low.endsWith('.webm')) return 'audio/webm'
  if (low.endsWith('.mp3')) return 'audio/mpeg'
  return 'application/octet-stream'
}
