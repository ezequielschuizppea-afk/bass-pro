// Pure TypeScript GP6 (.gpx) BCFZ/BCFS reader matching backend/gtp_io.py.

const GPX_LIMIT = 64 * 1024 * 1024
const BCFS_SECTOR = 4096
const ASCII = new TextDecoder('ascii', { fatal: false })

function isMagic(bytes: Uint8Array, sig: string): boolean {
  return bytes.length >= 4 &&
    bytes[0] === sig.charCodeAt(0) &&
    bytes[1] === sig.charCodeAt(1) &&
    bytes[2] === sig.charCodeAt(2) &&
    bytes[3] === sig.charCodeAt(3)
}

export function decompressBcfz(data: Uint8Array): Uint8Array {
  if (data.length < 8 || !isMagic(data, 'BCFZ')) {
    throw new Error('无效的 GP6 BCFZ 文件头')
  }
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength)
  const size = view.getUint32(4, true)
  if (size < 4 || size > GPX_LIMIT) {
    throw new Error('GP6 BCFZ 大小无效（上限 64 MB）')
  }
  let pos = 64
  const readBits = (count: number, little = false): number => {
    if (pos + count > data.length * 8) {
      throw new Error('GP6 BCFZ 位流不完整')
    }
    let val = 0
    for (let i = 0; i < count; i++) {
      const bit = (data[pos >> 3] >> (7 - (pos & 7))) & 1
      val |= bit << (little ? i : count - 1 - i)
      pos++
    }
    return val
  }

  const out = new Uint8Array(size)
  let written = 0
  while (written < size) {
    if (readBits(1)) {
      const width = readBits(4)
      const distance = readBits(width, true)
      const length = readBits(width, true)
      if (distance <= 0 || distance > written || length <= 0 || length > distance) {
        throw new Error('GP6 BCFZ 回溯指针无效')
      }
      const start = written - distance
      for (let i = 0; i < length && written < size; i++) {
        out[written++] = out[start + i]
      }
    } else {
      const count = readBits(2, true)
      if (!count) throw new Error('GP6 BCFZ 空字面量段')
      for (let i = 0; i < count && written < size; i++) {
        out[written++] = readBits(8)
      }
    }
  }
  return out
}

export function extractGpxScoreXml(input: Uint8Array): Uint8Array {
  const data = isMagic(input, 'BCFZ') ? decompressBcfz(input) : input
  if (!isMagic(data, 'BCFS') || data.length > GPX_LIMIT) {
    throw new Error('无效或过大的 GP6 BCFS 档案')
  }
  const fsLen = data.length - 4
  if (fsLen % BCFS_SECTOR !== 0) {
    throw new Error('GP6 BCFS 扇区不完整')
  }
  const fs = data.subarray(4)
  const view = new DataView(fs.buffer, fs.byteOffset, fs.byteLength)
  const sectors = Math.floor(fsLen / BCFS_SECTOR)

  for (let sector = 1; sector < sectors; sector++) {
    const off = sector * BCFS_SECTOR
    if (view.getUint32(off, true) !== 2) continue
    let nul = off + 4
    while (nul < off + 131 && fs[nul] !== 0) nul++
    const name = ASCII.decode(fs.subarray(off + 4, nul)).toLowerCase()
    if (name !== 'score.gpif') continue
    const size = view.getUint32(off + 140, true)
    const count = Math.ceil(size / BCFS_SECTOR)
    if (!count || 148 + 4 * count > BCFS_SECTOR || count >= sectors) {
      throw new Error('GP6 score.gpif 大小无效')
    }
    const out = new Uint8Array(count * BCFS_SECTOR)
    const seen = new Set<number>()
    for (let i = 0; i < count; i++) {
      const blk = view.getUint32(off + 148 + i * 4, true)
      if (blk < 1 || blk >= sectors || blk === sector || seen.has(blk)) {
        throw new Error('GP6 score.gpif 扇区列表无效')
      }
      seen.add(blk)
      out.set(fs.subarray(blk * BCFS_SECTOR, (blk + 1) * BCFS_SECTOR), i * BCFS_SECTOR)
    }
    return out.subarray(0, size)
  }
  throw new Error('GP6 档案中缺少 score.gpif')
}
