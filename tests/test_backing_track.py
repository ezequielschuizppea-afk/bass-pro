# -*- coding: utf-8 -*-
"""Tests for Guitar Pro 7/8 embedded BackingTrack extraction, streaming, and sync points."""
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from backend.audio_store import AudioStore, detect_audio_mime
from backend.gpif import read_gp7_zip
from backend.gtp_io import read_gtp
from backend.server import app

DESKTOP_GP = Path.home() / 'Desktop' / '贝斯谱'


def _minimal_gp_zip(extra_xml='', asset_name=None, asset_bytes=None):
    xml = f'''<?xml version="1.0" encoding="utf-8"?>
<GPIF>
  <Score><Title>Audio Test</Title><Artist>Tester</Artist></Score>
  <MasterTrack>
    <Tracks>0</Tracks>
    <Automations>
      <Automation><Type>Tempo</Type><Linear>false</Linear><Bar>0</Bar><Position>0</Position><Value>120 2</Value></Automation>
      <Automation><Type>SyncPoint</Type><Linear>false</Linear><Bar>0</Bar><Position>0</Position>
        <Value><BarIndex>0</BarIndex><BarOccurrence>0</BarOccurrence><ModifiedTempo>121.5</ModifiedTempo><OriginalTempo>120</OriginalTempo><FrameOffset>0</FrameOffset></Value>
      </Automation>
    </Automations>
  </MasterTrack>
  {extra_xml}
  <Tracks>
    <Track id="0">
      <Name>Bass</Name>
      <InstrumentSet><Type>electricBass</Type></InstrumentSet>
      <Staves><Staff><Properties><Property name="Tuning"><Pitches>28 33 38 43</Pitches></Property></Properties></Staff></Staves>
    </Track>
  </Tracks>
  <MasterBars><MasterBar><Time>4/4</Time><Bars>0</Bars></MasterBar></MasterBars>
  <Bars><Bar id="0"><Clef>F4</Clef><Voices>0 -1 -1 -1</Voices></Bar></Bars>
  <Voices><Voice id="0"><Beats>0</Beats></Voice></Voices>
  <Beats><Beat id="0"><Dynamic>MF</Dynamic><Rhythm ref="0"/><Notes>0</Notes></Beat></Beats>
  <Notes><Note id="0"><Properties><Property name="String"><String>0</String></Property><Property name="Fret"><Fret>3</Fret></Property></Properties></Note></Notes>
  <Rhythms><Rhythm id="0"><NoteValue>Whole</NoteValue></Rhythm></Rhythms>
</GPIF>'''
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('Content/score.gpif', xml.encode('utf-8'))
        if asset_name and asset_bytes is not None:
            z.writestr(asset_name, asset_bytes)
    buf.seek(0)
    return buf.getvalue()


class AudioStoreTests(unittest.TestCase):
    def test_magic_byte_detection(self):
        self.assertEqual(detect_audio_mime(b'fLaC\x00\x00\x00"', 'noext')[0], 'audio/flac')
        self.assertEqual(detect_audio_mime(b'OggS\x00\x02', 'noext')[0], 'audio/ogg')
        self.assertEqual(detect_audio_mime(b'RIFF\x24\x00\x00\x00WAVEfmt ', 'noext')[0], 'audio/wav')
        self.assertEqual(detect_audio_mime(b'\x00\x00\x00$ftypisom\x00\x00', 'fake.mp3')[0], 'audio/mp4')
        self.assertEqual(detect_audio_mime(b'ID3\x03\x00\x00', 'noext')[0], 'audio/mpeg')
        self.assertEqual(detect_audio_mime(b'\xff\xfb\xe0\x04' + b'\x00' * 8, 'noext')[0], 'audio/mpeg')
        self.assertEqual(detect_audio_mime(b'\x1aE\xdf\xa3' + b'\x00' * 8, 'noext')[0], 'audio/webm')

    def test_store_dedup_and_resolve(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AudioStore(Path(tmp))
            data = b'RIFF' + b'\x24\x00\x00\x00' + b'WAVEfmt ' + b'\x00' * 40
            a = store.store_stream(io.BytesIO(data), 'song.wav')
            b = store.store_stream(io.BytesIO(data), 'song_copy.wav')
            self.assertEqual(a['id'], b['id'])
            self.assertEqual(a['mimeType'], 'audio/wav')
            path, mime, _ = store.resolve(a['id'])
            self.assertEqual(mime, 'audio/wav')
            self.assertEqual(path.read_bytes(), data)
            with self.assertRaises(ValueError):
                store.resolve('../bad')

    def test_synthetic_backing_track_and_range_streaming(self):
        fake_wav = b'RIFF' + (1024).to_bytes(4, 'little') + b'WAVEfmt ' + b'\x00' * 2048
        extra = '''
  <Assets><Asset id="0">
    <OriginalFilePath>C:/music/demo_original.wav</OriginalFilePath>
    <OriginalFileSha1>1234567890abcdef</OriginalFileSha1>
    <EmbeddedFilePath>Content/Assets/1234567890abcdef.wav</EmbeddedFilePath>
  </Asset></Assets>
  <BackingTrack>
    <Name>Audio Track</Name>
    <PlaybackState>Solo</PlaybackState>
    <Enabled>true</Enabled>
    <AssetId>0</AssetId>
    <FramePadding>-6600</FramePadding>
    <ChannelStrip><Parameters>0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0 0.5 0.25 0.8</Parameters></ChannelStrip>
  </BackingTrack>'''
        gp_bytes = _minimal_gp_zip(extra, 'Content/Assets/1234567890abcdef.wav', fake_wav)
        client = app.test_client()
        resp = client.post('/api/score/open', data={'file': (io.BytesIO(gp_bytes), 'demo.gp')},
                           content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        score = resp.get_json()
        bt = score['backingTrack']
        self.assertTrue(bt['hasAudio'])
        self.assertFalse(bt['missing'])
        self.assertTrue(bt['solo'])
        self.assertFalse(bt['muted'])
        self.assertEqual(bt['framePadding'], -6600)
        self.assertEqual(bt['mimeType'], 'audio/wav')
        self.assertEqual(bt['name'], 'demo_original.wav')
        self.assertEqual(len(bt['syncPoints']), 1)
        self.assertAlmostEqual(bt['syncPoints'][0]['modifiedTempo'], 121.5)
        self.assertEqual(bt['pan'], round(0.25 * 127))
        self.assertEqual(bt['volume'], round(0.8 * 127))

        # Full response + Range request (206 Partial Content)
        with client.get(bt['audioUrl']) as full:
            self.assertEqual(full.status_code, 200)
            self.assertEqual(full.headers.get('Accept-Ranges'), 'bytes')
            self.assertEqual(full.mimetype, 'audio/wav')
        with client.get(bt['audioUrl'], headers={'Range': 'bytes=0-127'}) as partial:
            self.assertEqual(partial.status_code, 206)
            self.assertEqual(len(partial.data), 128)
            self.assertEqual(partial.data, fake_wav[:128])

        # Score round-trip through JSON export and transpose preserves backingTrack
        exp = client.post('/api/score/export', json={'score': score, 'format': 'json'})
        self.assertEqual(exp.status_code, 200)
        tr = client.post('/api/score/transpose', json={'score': score, 'semitones': 2})
        self.assertEqual(tr.status_code, 200)
        self.assertEqual(tr.get_json()['backingTrack']['id'], bt['id'])

        # Upload local audio route
        up = client.post('/api/audio/upload', data={'file': (io.BytesIO(fake_wav), 'cover.wav')},
                         content_type='multipart/form-data')
        self.assertEqual(up.status_code, 200)
        self.assertEqual(up.get_json()['source'], 'local')
        self.assertEqual(up.get_json()['mimeType'], 'audio/wav')

        # GP5 export still succeeds cleanly when backingTrack is present
        gp5 = client.post('/api/score/export', json={'score': score, 'format': 'gp5'})
        self.assertEqual(gp5.status_code, 200)
        self.assertGreater(len(gp5.data), 50)

    def test_real_gp8_audio_files_on_desktop(self):
        if not DESKTOP_GP.is_dir():
            self.skipTest('Desktop sample directory not available')
        cases = {
            'Color+Your+Night.gp': {'pad': 59700, 'mime': 'audio/mpeg', 'solo': False, 'missing': False},
            'R-Roselia.gp': {'pad': -6600, 'mime': 'audio/ogg', 'solo': True, 'missing': False},
            '崩坏.gp': {'pad': 0, 'missing': False},
            '剪刀刺客.gp': {'mime': 'audio/mp4', 'missing': False},
            '【原版】影色舞.gp': {'missing': True},
            '[BASS TAB] MyGO!!!!!_輪符雨.gp': {'missing': False},
            '[BASS TAB] MyGO!!!!!_エガクミライ_Easy ver..gp': {'missing': False, 'min_sync': 3},
        }
        for fname, expect in cases.items():
            p = DESKTOP_GP / fname
            if not p.is_file():
                continue
            score = read_gtp(str(p))
            bt = score.get('backingTrack')
            self.assertIsNotNone(bt, f'{fname}: expected backingTrack metadata')
            self.assertEqual(bt['missing'], expect['missing'], f'{fname}: missing mismatch')
            if 'pad' in expect:
                self.assertEqual(bt['framePadding'], expect['pad'], f'{fname}: framePadding mismatch')
            if 'mime' in expect:
                self.assertEqual(bt['mimeType'], expect['mime'], f'{fname}: mime mismatch')
            if 'solo' in expect:
                self.assertEqual(bt['solo'], expect['solo'], f'{fname}: solo mismatch')
            if 'min_sync' in expect:
                self.assertGreaterEqual(len(bt['syncPoints']), expect['min_sync'], f'{fname}: syncPoints mismatch')

        # Scan every .gp file under DESKTOP_GP to ensure zero crashes
        scanned = 0
        for root, _, files in os.walk(DESKTOP_GP):
            for f in files:
                if f.lower().endswith('.gp'):
                    score = read_gp7_zip(os.path.join(root, f), f)
                    self.assertTrue(score['tracks'], f)
                    scanned += 1
        self.assertGreaterEqual(scanned, 40)


if __name__ == '__main__':
    unittest.main()
