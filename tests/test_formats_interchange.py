"""Use real binary readers and independent parsers for interchange checks."""
import io
import unittest
import zipfile

import guitarpro
import music21

from backend.gtp_io import (export_midi_bytes, export_musicxml_bytes, import_music_file,
                            read_gtp, write_gtp)
from backend.jianpu import parse_jianpu_text, track_to_jianpu_text
from backend.score_model import create_demo_score, create_empty_score, duration_to_quarters


def pitches(score):
    return [[[sorted(n['midi'] for n in b['notes']) for b in m['beats']]
             for m in t['measures']] for t in score['tracks']]


def archive(name, body):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, body)
    return data.getvalue()


class GuitarProTests(unittest.TestCase):
    def test_legacy_voltas_must_be_consecutive(self):
        for version in ((3, 0, 0), (4, 0, 0)):
            for masks in ((2,), (5,), (1, 4), (1, 1), (3, 2)):
                with self.subTest(version=version, masks=masks):
                    s = create_empty_score(bars=3)
                    s['measures'][0]['repeatOpen'] = True
                    for h, mask in zip(s['measures'][1:], masks):
                        h['repeatAlternative'] = mask
                    with self.assertRaisesRegex(ValueError, r'Bar [23].*GP5'):
                        write_gtp(s, version=version)
                    modern = read_gtp(write_gtp(s, version=(5, 1, 0))[0])
                    self.assertEqual([h['repeatAlternative'] for h in modern['measures'] if 'repeatAlternative' in h],
                                     list(masks))
            s = create_empty_score(bars=6)
            for h, mask in zip(s['measures'], (0, 3, 12, 0, 1, 6)):
                if not mask:
                    h['repeatOpen'] = True
                else:
                    h['repeatAlternative'] = mask
            restored = read_gtp(write_gtp(s, version=version)[0])
            self.assertEqual([h.get('repeatAlternative', 0) for h in restored['measures']], [0, 3, 12, 0, 1, 6])

    def test_invalid_gpif_fields_report_the_problem(self):
        source = """<GPIF><MasterTrack><Automations><Automation><Type>Tempo</Type>
        <Value>86 2</Value></Automation></Automations></MasterTrack>
        <Tracks><Track id="0"><Properties><Property name="Tuning"><Pitches>28 33 38 43</Pitches>
        </Property></Properties></Track></Tracks>
        <MasterBars><MasterBar><Time>3/4</Time><Bars>0</Bars></MasterBar></MasterBars>
        <Bars><Bar id="0"><Voices>0</Voices></Bar></Bars>
        <Voices><Voice id="0"><Beats>0</Beats></Voice></Voices>
        <Beats><Beat id="0"><Notes>0</Notes><Rhythm ref="0"/></Beat></Beats>
        <Rhythms><Rhythm id="0"><PrimaryTuplet num="3" den="2"/></Rhythm></Rhythms>
        <Notes><Note id="0"><Properties><Property name="Midi"><Midi>28</Midi></Property>
        <Property name="String"><String>0</String></Property><Property name="Fret"><Fret>0</Fret>
        </Property></Properties></Note></Notes></GPIF>"""
        for old, new, message in [
            ('3/4', '3/0', 'meter'), ('3/4', '0/4', 'meter'), ('3/4', '3', 'meter'),
            ('86 2', '0', 'tempo'), ('86 2', 'NaN', 'tempo'), ('86 2', 'Infinity', 'tempo'),
            ('86 2', 'unknown', 'tempo'), ('86 2', '1001', 'tempo'),
            ('num="3"', 'num="-1"', 'tuplet'), ('den="2"', 'den="0"', 'tuplet'),
            ('den="2"', '', 'tuplet'), ('num="3"', 'num="999"', 'tuplet'),
            ('<Midi>28', '<Midi>128', 'pitch'), ('28 33', '-1 33', 'pitch'),
            ('<Fret>0', '<Fret>100', 'pitch'), ('<Fret>0', '<Fret>-1', 'fret'),
        ]:
            with self.subTest(field=old, value=new), self.assertRaisesRegex(ValueError, message):
                read_gtp(archive('Content/score.gpif', source.replace(old, new)), 'invalid.gp')

    def test_header_tempo_overrides_stale_beat_zero(self):
        score = create_demo_score()
        score['measures'][1]['tempo'] = 72
        for tr in score['tracks']:
            tr['measures'][1]['beats'][0]['tempo'] = 130
        score['tracks'][0]['measures'][1]['beats'][1]['tempo'] = 95
        for version in ((3, 0, 0), (4, 0, 0), (5, 1, 0)):
            restored = read_gtp(write_gtp(score, version=version)[0])
            self.assertEqual(restored['measures'][1]['tempo'], 72)
            self.assertEqual(restored['tracks'][0]['measures'][1]['beats'][1]['tempo'], 95)
        for write, ext in [(export_midi_bytes, 'mid'), (export_musicxml_bytes, 'xml')]:
            restored = import_music_file(write(score), 'test.' + ext)
            self.assertEqual(restored['measures'][1]['tempo'], 72)
            self.assertEqual(restored['tracks'][0]['measures'][1]['beats'][1]['tempo'], 95)
        restored = parse_jianpu_text(track_to_jianpu_text(score))
        self.assertEqual(restored['measures'][1]['tempo'], 72)
        self.assertEqual(restored['tracks'][0]['measures'][1]['beats'][1]['tempo'], 95)
        self.assertEqual(score['tracks'][0]['measures'][1]['beats'][0]['tempo'], 130)

    def test_real_readers_all_legacy_versions(self):
        score = create_demo_score()
        score['meta'].update(title='西湖', encoding='gbk')
        score['tracks'][0]['name'] = '贝斯'
        score['measures'][1].update(marker={'title': '副歌'}, keySignature='BMajorFlat',
                                    tempo=86, timeSignature={'num': 8, 'den': 8})
        score['measures'][2].update(repeatAlternative=1, repeatClose=2)
        score['measures'][3].update(repeatAlternative=2)
        score['measures'][3].pop('repeatClose')
        beat = score['tracks'][0]['measures'][0]['beats'][0]
        beat['lyrics'] = '测试'
        beat['effect'] = {'slap': True}
        beat['notes'][0]['effect'] = {'bend': {'type': 'release', 'semitones': 2}, 'hammer': True,
                                     'palmMute': True, 'letRing': True, 'slide': 'shift', 'harmonic': 'tap'}
        score['tracks'][0]['measures'][0]['beats'][2]['notes'][0]['type'] = 'ghost'
        for version in ((3, 0, 0), (4, 0, 0), (5, 1, 0)):
            with self.subTest(version=version):
                raw, enc = write_gtp(score, version=version)
                self.assertEqual(enc, 'gbk')
                song = guitarpro.parse(io.BytesIO(raw), encoding=enc)
                self.assertEqual(song.title, '西湖')
                self.assertEqual(song.measureHeaders[1].keySignature, guitarpro.KeySignature.BMajorFlat)
                self.assertEqual(song.measureHeaders[2].repeatClose, 1)
                bend = song.tracks[0].measures[0].voices[0].beats[0].notes[0].effect.bend
                self.assertEqual([(p.position, p.value) for p in bend.points], [(0, 0), (6, 4), (12, 0)])
                restored = read_gtp(raw)
                self.assertEqual(pitches(score), pitches(restored))
                self.assertEqual([t['channel'] for t in restored['tracks']], [0, 1, 9])
                bars = restored['measures']
                self.assertEqual(bars[1]['tempo'], 86)
                self.assertEqual(bars[1]['timeSignature'], {'num': 8, 'den': 8})
                self.assertEqual(bars[1]['marker']['title'], '副歌')
                self.assertTrue(bars[0]['repeatOpen'])
                self.assertNotIn('repeatClose', bars[0])
                self.assertEqual(bars[2]['repeatClose'], 2)
                self.assertEqual([h['repeatAlternative'] for h in bars[2:]], [1, 2])
                beats = restored['tracks'][0]['measures'][0]['beats']
                self.assertEqual(beats[2]['notes'][0]['type'], 'ghost')
                self.assertEqual(beats[1]['notes'][0]['type'], 'dead')
                self.assertTrue(beats[0]['effect']['slap'])
                fx = beats[0]['notes'][0]['effect']
                self.assertEqual(fx['bend'], {'type': 'release', 'semitones': 2})
                self.assertTrue(fx['hammer'] and fx['letRing'])
                self.assertEqual(fx['slide'], 'shift')
                if version[0] >= 4:
                    self.assertTrue(fx['palmMute'])
                    self.assertEqual(fx['harmonic'], 'tap')
                    self.assertEqual(beats[0]['lyrics'], '测试')

    def test_utf8_detection_and_byte_safe_limits(self):
        score = create_empty_score(title='西湖🎸')
        score['tracks'][0]['name'] = '贝' * 20
        score['measures'][0]['marker'] = {'title': '段' * 128}
        raw, enc = write_gtp(score)
        self.assertEqual(enc, 'utf-8')
        restored = read_gtp(raw)
        self.assertEqual(restored['meta']['title'], '西湖🎸')
        self.assertEqual(restored['tracks'][0]['name'], '贝' * 13)
        self.assertEqual(restored['measures'][0]['marker']['title'], '段' * 85)

    def test_double_dot_tie_capo_and_tuples(self):
        s = parse_jianpu_text('| 1.. __0 | _1@3:2 _1@3:2 _1@3:2 |')
        tr = s['tracks'][0]
        tr['capo'] = 2
        for m in tr['measures']:
            for b in m['beats']:
                for n in b['notes']:
                    n['midi'] += 2
        restored = read_gtp(write_gtp(s)[0])['tracks'][0]
        self.assertEqual(restored['capo'], 2)
        first = restored['measures'][0]['beats']
        self.assertEqual(first[1]['notes'][0]['type'], 'tie')
        self.assertEqual(first[1]['notes'][0]['midi'], 38)
        self.assertEqual(sum(duration_to_quarters(b['duration']) for b in first), 2)
        self.assertEqual(restored['measures'][1]['beats'][0]['duration']['tuplet'], {'enters': 3, 'times': 2})

    def test_unrepresentable_tabs_do_not_silently_change_pitch(self):
        s = parse_jianpu_text("| 1''''' |")
        self.assertTrue(s['tracks'][0]['measures'][0]['beats'][0]['notes'][0]['unplayable'])
        with self.assertRaisesRegex(ValueError, 'pitch'):
            write_gtp(s)

    def test_gpif_zip_tracks_voices_and_automation(self):
        gpif = """<GPIF xmlns="http://example.org/gpif">
        <Score><Title>测试</Title></Score>
        <MasterTrack><Tracks>4 2</Tracks><Automations><Automation><Type>Tempo</Type>
        <Bar>0</Bar><Value>86 2</Value></Automation></Automations></MasterTrack>
        <Tracks><Track id="2"><Name>Piano</Name></Track>
        <Track id="4"><Name>Bass</Name><Staves><Staff><Properties>
        <Property name="Tuning"><Pitches>28 33 38 43</Pitches></Property>
        <Property name="CapoFret"><Fret>2</Fret></Property></Properties></Staff></Staves></Track></Tracks>
        <MasterBars><MasterBar><Time>3/4</Time><Key><AccidentalCount>-2</AccidentalCount></Key>
        <Section><Text>开头</Text></Section><Repeat start="true"/><Bars>2 3</Bars></MasterBar>
        <MasterBar><AlternateEndings>1 3</AlternateEndings><Repeat end="true" count="3"/>
        <Bars>4 4</Bars></MasterBar></MasterBars>
        <Bars><Bar id="2"><Voices>-1 7</Voices></Bar><Bar id="3"><Voices>8 9</Voices></Bar>
        <Bar id="4"><Voices>-1</Voices></Bar></Bars>
        <Voices><Voice id="7"><Beats>0</Beats></Voice><Voice id="8"><Beats>1</Beats></Voice>
        <Voice id="9"><Beats>2</Beats></Voice></Voices>
        <Beats><Beat id="0"><Notes>0</Notes><Rhythm ref="0"/></Beat>
        <Beat id="1"><Notes>1</Notes><Rhythm ref="0"/></Beat>
        <Beat id="2"><Notes>2</Notes><Rhythm ref="1"/></Beat></Beats>
        <Rhythms><Rhythm id="0"><NoteValue>Half</NoteValue><AugmentationDot count="1"/></Rhythm>
        <Rhythm id="1"><NoteValue>Quarter</NoteValue></Rhythm></Rhythms>
        <Notes><Note id="0"><Vibrato>Slight</Vibrato><Properties>
        <Property name="String"><String>0</String></Property><Property name="Fret"><Fret>3</Fret></Property>
        <Property name="PalmMuted"><Enable/></Property><Property name="Slide"><Flags>4</Flags></Property>
        </Properties></Note>
        <Note id="1"><Properties><Property name="Midi"><Midi>60</Midi></Property></Properties></Note>
        <Note id="2"><Properties><Property name="Midi"><Midi>64</Midi></Property></Properties></Note>
        </Notes></GPIF>"""
        score = read_gtp(archive('Content/score.gpif', gpif), 'test.gp')
        self.assertEqual(score['meta']['title'], '测试')
        self.assertEqual(score['meta']['tempo'], 86)
        self.assertEqual(score['measures'][1]['repeatAlternative'], 5)
        self.assertEqual(score['measures'][1]['repeatClose'], 3)
        self.assertEqual(score['measures'][1]['keySignature'], 'BMajorFlat')
        bass, piano = score['tracks']
        note = bass['measures'][0]['beats'][0]['notes'][0]
        self.assertEqual((note['midi'], note['string'], note['fret']), (33, 4, 3))
        self.assertEqual(note['effect'], {'slide': 'outDown', 'vibrato': True, 'palmMute': True})
        self.assertFalse(piano['isPercussion'])
        self.assertEqual(pitches(score)[1][0], [[60, 64], [60]])
        self.assertEqual(piano['measures'][0]['beats'][1]['notes'][0]['type'], 'tie')
        self.assertEqual(sum(duration_to_quarters(b['duration']) for b in piano['measures'][1]['beats']), 3)


class ExchangeTests(unittest.TestCase):
    def test_midi_xml_reads_and_exports(self):
        score = create_demo_score()
        score['meta']['title'] = '西湖'
        score['measures'][1].update(tempo=86, keySignature='BMajorFlat', timeSignature={'num': 8, 'den': 8})
        score['tracks'][0]['measures'][0]['beats'][0]['lyrics'] = '测试'
        for writer, ext in [(export_musicxml_bytes, 'musicxml'), (export_midi_bytes, 'mid')]:
            with self.subTest(ext=ext):
                data = writer(score)
                independent = music21.converter.parseData(data if ext == 'mid' else data.decode(),
                                                          format='midi' if ext == 'mid' else 'musicxml')
                self.assertEqual(len(independent.parts), 3)
                self.assertEqual([p.offset for p in independent.parts], [0, 0, 0])
                self.assertEqual([len(p.getElementsByClass('Measure')) for p in independent.parts], [4, 4, 4])
                result = import_music_file(data, 'example.' + ext)
                self.assertEqual(pitches(result), pitches(score))
                self.assertEqual(result['meta']['title'], '西湖')
                self.assertEqual([t['channel'] for t in result['tracks']], [0, 1, 9])
                self.assertTrue(result['tracks'][2]['isPercussion'])
                self.assertEqual(result['measures'][1]['keySignature'], 'BMajorFlat')
                self.assertEqual(result['measures'][1]['tempo'], 86)
                self.assertEqual(result['tracks'][0]['measures'][0]['beats'][0]['lyrics'], '测试')
                if ext == 'musicxml':
                    self.assertEqual(result['tracks'][0]['measures'][2]['beats'][0]['chord'], 'Cmaj7')
                    self.assertEqual(result['tracks'][2]['measures'][0]['beats'][0]['notes'][0]['velocity'], 110)
                    self.assertEqual(result['measures'][-1]['repeatClose'], 2)
                    self.assertEqual(pitches(import_music_file(archive('score.xml', data), 'demo.mxl')), pitches(score))

    def test_musicxml_keeps_eight_strings(self):
        s = create_empty_score(preset_key='guitar_8_std')
        copy = import_music_file(export_musicxml_bytes(s), 'test.xml')
        self.assertEqual(copy['tracks'][0]['tuning'], s['tracks'][0]['tuning'])

    def test_malformed_archives_and_scores(self):
        for ext in ('mid', 'musicxml', 'mxl'):
            with self.assertRaises(ValueError):
                import_music_file(b'wrong format', 'broken.' + ext)
        for ext in ('gp', 'gp3', 'gp4', 'gp5'):
            with self.assertRaises(ValueError):
                read_gtp(b'wrong format', 'broken.' + ext)
