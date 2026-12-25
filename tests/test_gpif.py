"""GPIF regression fixtures use reusable IDs, as in real GP7/8 exports."""
import io
import unittest
import zipfile
from unittest.mock import patch

import guitarpro as gp

from backend.gtp_io import read_gtp, write_gtp
from backend.score_model import duration_to_quarters


class CountingStream(io.BytesIO):
    bytes_read = 0

    def read(self, size=-1):
        result = super().read(size)
        self.bytes_read += len(result)
        return result


def archive(xml, audio=False):
    out = CountingStream()
    with zipfile.ZipFile(out, 'w') as z:
        if audio:
            with z.open('Content/Assets/audio.raw', 'w') as f:
                for _ in range(128):
                    f.write(bytes(65536))
        z.writestr('Content/score.gpif', xml)
    out.seek(0)
    return out


def prop(name, value='<Enable/>'):
    return f'<Property name="{name}">{value}</Property>'


def note(nid, midi, props='', extra=''):
    if midi is not None:
        props += prop('Midi', f'<Number>{midi}</Number>')
    return f'<Note id="{nid}">{extra}<Properties>{props}</Properties></Note>'


def instrument(tid, kind, channel, program, tuning, extra=''):
    return f"""<Track id="{tid}"><Name>Part {tid}</Name>
    <InstrumentSet><Type>{kind}</Type></InstrumentSet>
    <MidiConnection><PrimaryChannel>{channel}</PrimaryChannel></MidiConnection>
    <Sounds><Sound><MIDI><Program>{program}</Program></MIDI></Sound></Sounds>
    <Staves><Staff><Properties>{prop('Tuning', f'<Pitches>{tuning}</Pitches>')}
    </Properties></Staff></Staves>{extra}</Track>"""


def single(notes, beats, track=None, master='', header='', rhythms=''):
    track = track or instrument(0, 'electricPiano', 3, 4, '40 45 50 55 59 64')
    ids = ' '.join(str(i) for i in range(len(beats)))
    beat_defs = ''.join(f'<Beat id="{i}">{b}</Beat>' for i, b in enumerate(beats))
    return archive(f"""<GPIF>{master}<Tracks>{track}</Tracks><MasterBars>
    <MasterBar><Time>4/4</Time>{header}<Bars>0</Bars></MasterBar></MasterBars>
    <Bars><Bar id="0"><Voices>0 -1 -1 -1</Voices></Bar></Bars>
    <Voices><Voice id="0"><Beats>{ids}</Beats></Voice></Voices>
    <Beats>{beat_defs}</Beats><Notes>{notes}</Notes><Rhythms>{rhythms}</Rhythms></GPIF>""")


class GPIFTests(unittest.TestCase):
    def test_realistic_drums_reusable_notes_and_seekable_audio_archive(self):
        placeholder = '<Pitch><Step>C</Step><Octave>-1</Octave></Pitch>'
        dummy = prop('ConcertPitch', placeholder) + prop('TransposedPitch', placeholder)
        arts = """<Articulations><Articulation id="17">
        <OutputMidiNumber>38</OutputMidiNumber></Articulation></Articulations>"""
        kit = instrument(0, 'drumKit', 2, 0, '0 0 0 0 0 0', arts)
        voice = instrument(1, 'violin', 15, 40, '40 45 50 55 59 64', """
        <RSE><ChannelStrip><Parameters>0 0 0 0 0 0 0 0 0 0 0 0.25 0.8</Parameters>
        <Automations><Automation><Type>DSPParam_12</Type><Bar>0</Bar>
        <Position>0</Position><Value>0.64</Value></Automation></Automations></ChannelStrip></RSE>""")
        notes = (note(0, 49, dummy + prop('Fret', '<Fret>40</Fret>'))
                 + note(1, None, dummy + prop('Fret', '<Fret>42</Fret>'))
                 + note(2, None, dummy, '<InstrumentArticulation>17</InstrumentArticulation>')
                 + note(3, 70, prop('String', '<String>0</String>') + prop('Fret', '<Fret>9</Fret>')))
        source = archive(f"""<GPIF><MasterTrack><Tracks>1 0</Tracks></MasterTrack>
        <Tracks>{kit}{voice}</Tracks><MasterBars><MasterBar><Bars>2 3</Bars></MasterBar>
        <MasterBar><Bars>2 3</Bars></MasterBar></MasterBars>
        <Bars><Bar id="2"><Voices>8</Voices></Bar><Bar id="3"><Voices>9</Voices></Bar></Bars>
        <Voices><Voice id="8"><Beats>0</Beats></Voice><Voice id="9"><Beats>1 1</Beats></Voice></Voices>
        <Beats><Beat id="0"><Notes>3</Notes></Beat><Beat id="1"><Notes>0 1 2</Notes></Beat></Beats>
        <Notes>{notes}</Notes></GPIF>""", audio=True)

        opened = []
        original = zipfile.ZipFile.open

        def inspect_open(z, entry, *args, **kwargs):
            opened.append(entry.filename if isinstance(entry, zipfile.ZipInfo) else entry)
            return original(z, entry, *args, **kwargs)

        with patch.object(zipfile.ZipFile, 'open', inspect_open):
            score = read_gtp(source)
        self.assertEqual(opened, ['Content/score.gpif'])
        self.assertLess(source.bytes_read, 128 * 1024)
        singer, drums = score['tracks']
        self.assertEqual((singer['instrument'], singer['channel'], singer['volume'], singer['pan']),
                         (40, 15, 81, 32))
        self.assertEqual(singer['tuning'], [])
        self.assertEqual(singer['measures'][0]['beats'][0]['notes'][0]['midi'], 70)
        self.assertTrue(drums['isPercussion'])
        self.assertEqual((drums['channel'], drums['clef'], drums['tuning']), (2, 'percussion', []))
        hits = [b for m in drums['measures'] for b in m['beats']]
        self.assertEqual([[n['midi'] for n in b['notes']] for b in hits], [[49, 42, 38]] * 4)
        self.assertEqual(len(set(b['id'] for b in hits)), 4)

    def test_multi_staff_voices_merge_by_onset_without_losing_occurrences(self):
        xml = """<GPIF><Tracks><Track id="4"><InstrumentSet><Type>acousticPiano</Type>
        </InstrumentSet><Staves><Staff/><Staff/></Staves></Track>
        <Track id="5"><MidiConnection><PrimaryChannel>9</PrimaryChannel></MidiConnection></Track></Tracks>
        <MasterBars><MasterBar><Bars>2 4 6</Bars></MasterBar></MasterBars>
        <Bars><Bar id="2"><Clef>G2</Clef><Voices>0 -1 1</Voices></Bar>
        <Bar id="4"><Clef>F4</Clef><Voices>-1 2</Voices></Bar>
        <Bar id="6"><Voices>3</Voices></Bar></Bars>
        <Voices><Voice id="0"><Beats>0</Beats></Voice><Voice id="1"><Beats>1 1</Beats></Voice>
        <Voice id="2"><Beats>2</Beats></Voice><Voice id="3"><Beats>3</Beats></Voice></Voices>
        <Beats><Beat id="0"><Rhythm ref="0"/><Notes>0</Notes></Beat>
        <Beat id="1"><Notes>1</Notes></Beat><Beat id="2"><Rhythm ref="0"/><Notes>2</Notes></Beat>
        <Beat id="3"><Notes>3</Notes></Beat></Beats>
        <Rhythms><Rhythm id="0"><NoteValue>Half</NoteValue></Rhythm></Rhythms>"""
        notes = ''.join(note(i, midi) for i, midi in enumerate((72, 63, 45, 38)))
        piano, kit = read_gtp(archive(xml + f'<Notes>{notes}</Notes></GPIF>'), 'band.gp')['tracks']
        beats = piano['measures'][0]['beats']
        self.assertEqual([s['clef'] for s in piano['staves']], ['G2', 'F4'])
        self.assertEqual([(n['staff'], n['voice'], n['midi']) for b in beats for n in b['notes']
                          if not n.get('continuation')], [(0, 0, 72), (0, 2, 63), (1, 1, 45), (0, 2, 63)])
        self.assertEqual([n['midi'] for n in beats[1]['notes'] if n.get('continuation')], [72, 45])
        self.assertEqual([[n['string'] for n in b['notes']] for b in beats], [[1, 2, 3], [1, 2, 3]])
        self.assertEqual(sum(duration_to_quarters(b['duration']) for b in beats), 2)
        self.assertTrue(kit['isPercussion'])
        self.assertEqual(kit['measures'][0]['beats'][0]['notes'][0]['midi'], 38)

    def test_tempo_events_between_beats_survive_gp5_export(self):
        master = '<MasterTrack><Automations>' + ''.join(
            f'<Automation><Type>Tempo</Type><Bar>0</Bar><Position>{pos}</Position>'
            f'<Value>{bpm} 2</Value><Linear>{linear}</Linear></Automation>'
            for pos, bpm, linear in ((0, 155, 'false'), (0.3625, 110, 'true'), (0.5, 95, 'false'))
        ) + '</Automations></MasterTrack>'
        marker = '<Section><Letter>A</Letter><Text>Start</Text></Section>'
        rhythm = '<Rhythm id="1"><NoteValue>Half</NoteValue></Rhythm>'
        score = read_gtp(single(note(0, 68), ['<Rhythm ref="1"/><Notes>0</Notes>'] * 2,
                                master=master, header=marker, rhythms=rhythm))
        header = score['measures'][0]
        self.assertEqual(header['tempo'], 155)
        self.assertEqual(header['marker']['letter'], 'A')
        self.assertEqual(header['tempoChanges'][1], {'position': 0.3625, 'linear': True, 'bpm': 110})
        restored = read_gtp(write_gtp(score)[0])
        self.assertEqual(restored['measures'][0]['tempo'], 155)
        self.assertEqual(sorted((c['position'], c['bpm']) for c in restored['measures'][0]['tempoChanges']),
                         [(0.3625, 110), (0.5, 95)])
        self.assertEqual(len(restored['tracks'][0]['measures'][0]['beats']), 2)

    def test_gp5_nonfretted_voice_lanes_are_unique(self):
        score = read_gtp(single(note(0, 55), ['<Notes>0</Notes>']))
        raw, enc = write_gtp(score)
        song = gp.parse(io.BytesIO(raw), encoding=enc)
        other = song.tracks[0].measures[0].voices[1]
        beat = gp.Beat(voice=other, status=gp.BeatStatus.normal)
        beat.notes = [gp.Note(beat=beat, string=1, value=63, type=gp.NoteType.normal)]
        other.beats.append(beat)
        dest = io.BytesIO()
        gp.write(song, dest, version=(5, 1, 0), encoding=enc)
        restored = read_gtp(dest.getvalue())['tracks'][0]['measures'][0]['beats']
        self.assertEqual([(n['midi'], n.get('voice', 0), n['string']) for n in restored[0]['notes']],
                         [(55, 0, 1), (63, 1, 2)])

    def test_note_and_beat_properties_and_rhythm(self):
        fx = ''.join(prop(name) for name in ('Bended', 'Tapped', 'HopoOrigin', 'PalmMuted'))
        fx += prop('Slide', '<Flags>20</Flags>') + prop('HarmonicType', '<HType>Pinch</HType>')
        for name, val in [('OriginValue', 0), ('MiddleValue', 100), ('MiddleOffset1', 50),
                          ('MiddleOffset2', 75), ('DestinationValue', 0), ('DestinationOffset', 100)]:
            fx += prop('Bend' + name, f'<Float>{val}</Float>')
        notes = (note(0, 64, fx, '<Tie origin="true"/><LetRing/><Accent>5</Accent>')
                 + note(1, 64, prop('HopoDestination'), '<Tie destination="true"/>')
                 + note(2, 65, prop('Muted')) + note(3, 62, '', '<AntiAccent>Normal</AntiAccent>'))
        beat_fx = prop('Slapped') + prop('VibratoWTremBar', '<Strength>Wide</Strength>')
        beats = [f'<Notes>0</Notes><Properties>{beat_fx}</Properties><FreeText>test</FreeText>'
                 '<Lyrics><Line>word</Line></Lyrics><Chord>D</Chord>',
                 '<Notes>1</Notes>', '<Notes>2</Notes>', '<Rhythm ref="7"/><Notes>3</Notes>']
        rhythms = """<Rhythm id="7"><NoteValue>16th</NoteValue><AugmentationDot count="2"/>
        <PrimaryTuplet num="3" den="2"/></Rhythm>"""
        s = read_gtp(single(notes, beats, rhythms=rhythms))
        a, b, c, d = s['tracks'][0]['measures'][0]['beats']
        self.assertEqual((a['lyrics'], a['text'], a['chord']), ('word', 'test', 'D'))
        self.assertEqual(a['effect'], {'slap': True, 'vibrato': True, 'vibratoWTremBar': 'Wide', 'tapping': True})
        fx = a['notes'][0]['effect']
        self.assertTrue(all(fx[x] for x in ('tieOrigin', 'hammer', 'letRing', 'palmMute', 'accent', 'staccato')))
        self.assertEqual(fx['slides'], ['outDown', 'inBelow'])
        self.assertEqual(fx['harmonic'], 'pinch')
        self.assertEqual(fx['bend']['semitones'], 2)
        self.assertEqual(fx['bend']['points'][2], {'offset': 0.75, 'semitones': 2})
        self.assertTrue(b['notes'][0]['effect']['hopoDestination'])
        self.assertEqual([x['notes'][0]['type'] for x in (b, c, d)], ['tie', 'dead', 'ghost'])
        self.assertEqual(d['duration'], {'value': 16, 'dotted': False, 'doubleDotted': True,
                                         'tuplet': {'enters': 3, 'times': 2}})

    def test_changing_chord_ties_minor_key_and_native_grace_roundtrip(self):
        notes = note(0, 66) + note(1, 69) + note(2, 69, '', '<Tie destination="true"/>') + note(3, 88)
        beats = ['<Notes>0 1</Notes>', '<Notes>3 0 2</Notes>',
                 '<GraceNotes>BeforeBeat</GraceNotes><Notes>0</Notes>', '<Notes>1</Notes>']
        key = '<Key><Mode>Minor</Mode><AccidentalCount>1</AccidentalCount></Key>'
        score = read_gtp(single(notes, beats, header=key))
        for version in ((3, 0, 0), (4, 0, 0), (5, 1, 0)):
            with self.subTest(version=version):
                raw, enc = write_gtp(score, version=version)
                song = gp.parse(io.BytesIO(raw), encoding=enc)
                self.assertEqual(song.measureHeaders[0].keySignature, gp.KeySignature.EMinor)
                self.assertEqual(song.tracks[0].measures[0].voices[0].beats[-1].notes[0].effect.grace.fret, 66)
                again = read_gtp(raw)['tracks'][0]['measures'][0]['beats']
                self.assertEqual([sorted(n['midi'] for n in b['notes']) for b in again],
                                 [[66, 69], [66, 69, 88], [66], [69]])
                self.assertEqual(again[2]['graceNotes'], 'BeforeBeat')
