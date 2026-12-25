# -*- coding: utf-8 -*-
"""Disk-backed cache for Guitar Pro embedded audio and user-imported backing tracks."""
from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

_ID_RE = re.compile(r'^[0-9a-f]{32}$')
_MAX_CACHE_BYTES = 1024 * 1024 * 1024  # 1 GiB
_MAX_CACHE_FILES = 32
_MAX_AUDIO_BYTES = 128 * 1024 * 1024   # 128 MiB per audio track

_EXT_MIME = {
    '.mp3': ('audio/mpeg', '.mp3'),
    '.flac': ('audio/flac', '.flac'),
    '.wav': ('audio/wav', '.wav'),
    '.ogg': ('audio/ogg', '.ogg'),
    '.oga': ('audio/ogg', '.ogg'),
    '.opus': ('audio/ogg', '.ogg'),
    '.m4a': ('audio/mp4', '.m4a'),
    '.mp4': ('audio/mp4', '.m4a'),
    '.aac': ('audio/aac', '.aac'),
    '.webm': ('audio/webm', '.webm'),
}

ALLOWED_AUDIO_EXTS = set(_EXT_MIME.keys())


def detect_audio_mime(head: bytes, filename: str = '') -> tuple[str, str]:
    """Detect real audio MIME type and canonical extension from magic bytes first."""
    if len(head) >= 4:
        if head[:4] == b'fLaC':
            return 'audio/flac', '.flac'
        if head[:4] == b'OggS':
            return 'audio/ogg', '.ogg'
        if head[:4] == b'RIFF' and len(head) >= 12 and head[8:12] == b'WAVE':
            return 'audio/wav', '.wav'
        if head[:4] == b'\x1aE\xdf\xa3':
            return 'audio/webm', '.webm'
        if len(head) >= 8 and head[4:8] == b'ftyp':
            return 'audio/mp4', '.m4a'
    if len(head) >= 3 and head[:3] == b'ID3':
        return 'audio/mpeg', '.mp3'
    if len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        # Distinguish ADTS AAC (layer bits == 00) from MPEG Audio (layer bits != 00)
        if (head[1] & 0x06) == 0:
            return 'audio/aac', '.aac'
        return 'audio/mpeg', '.mp3'
    ext = Path(filename or '').suffix.lower()
    if ext in _EXT_MIME:
        return _EXT_MIME[ext]
    guessed = mimetypes.guess_type(filename or '')[0]
    if guessed and guessed.startswith('audio/'):
        return guessed, ext or '.bin'
    return 'application/octet-stream', ext or '.bin'


class AudioStore:
    """Thread-safe local audio cache with SHA-256 deduplication and LRU eviction."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._items: dict[str, dict] = {}
        self._by_hash: dict[str, str] = {}

    def _evict(self, reserve_bytes: int = 0) -> None:
        total = sum(item['size'] for item in self._items.values())
        while self._items and (len(self._items) >= _MAX_CACHE_FILES or total + reserve_bytes > _MAX_CACHE_BYTES):
            oldest_id = min(self._items, key=lambda k: self._items[k]['lastAccess'])
            entry = self._items.pop(oldest_id, None)
            if entry:
                total -= entry['size']
                self._by_hash.pop(entry['sha256'], None)
                try:
                    entry['path'].unlink(missing_ok=True)
                except OSError:
                    pass

    def store_stream(self, stream, filename: str = '', sha1_hint: str = '') -> dict:
        """Stream audio bytes to disk, detect MIME type, deduplicate, and return metadata."""
        head = b''
        hasher = hashlib.sha256()
        size = 0
        tmp_id = uuid.uuid4().hex
        tmp_path = self.root / f'.{tmp_id}.part'
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            with open(tmp_path, 'wb') as out:
                while True:
                    chunk = stream.read(256 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > _MAX_AUDIO_BYTES:
                        raise ValueError('音频文件超过 128 MB 上限')
                    if len(head) < 32:
                        head += chunk[:32 - len(head)]
                    hasher.update(chunk)
                    out.write(chunk)
            if size == 0:
                raise ValueError('音频文件为空')
            mime, ext = detect_audio_mime(head, filename)
            digest = hasher.hexdigest()
            now = time.monotonic()
            with self._lock:
                existing_id = self._by_hash.get(digest)
                if existing_id and existing_id in self._items and self._items[existing_id]['path'].is_file():
                    tmp_path.unlink(missing_ok=True)
                    item = self._items[existing_id]
                    item['lastAccess'] = now
                    return {
                        'id': existing_id,
                        'audioUrl': f'/api/audio/{existing_id}',
                        'mimeType': item['mimeType'],
                        'size': item['size'],
                        'ext': item['ext'],
                        'filename': filename or item['filename'],
                    }
                self._evict(reserve_bytes=size)
                audio_id = uuid.uuid4().hex
                final_path = self.root / f'{audio_id}{ext}'
                os.replace(tmp_path, final_path)
                self._items[audio_id] = {
                    'path': final_path,
                    'mimeType': mime,
                    'size': size,
                    'ext': ext,
                    'filename': filename or f'audio{ext}',
                    'sha256': digest,
                    'sha1Hint': sha1_hint,
                    'lastAccess': now,
                }
                self._by_hash[digest] = audio_id
                return {
                    'id': audio_id,
                    'audioUrl': f'/api/audio/{audio_id}',
                    'mimeType': mime,
                    'size': size,
                    'ext': ext,
                    'filename': filename or f'audio{ext}',
                }
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    def resolve(self, audio_id: str) -> tuple[Path, str, str]:
        if not isinstance(audio_id, str) or not _ID_RE.match(audio_id):
            raise ValueError('Invalid audio id')
        with self._lock:
            item = self._items.get(audio_id)
            if not item or not item['path'].is_file():
                raise FileNotFoundError('Audio track not found or expired')
            item['lastAccess'] = time.monotonic()
            return item['path'], item['mimeType'], item['filename']

    def clear(self) -> None:
        with self._lock:
            for item in self._items.values():
                try:
                    item['path'].unlink(missing_ok=True)
                except OSError:
                    pass
            self._items.clear()
            self._by_hash.clear()
        if self.root.is_dir():
            try:
                self.root.rmdir()
            except OSError:
                pass
