"""GP6 GPX containers and old GPIF conventions. No external fixtures required."""
import io
from pathlib import Path
import struct
import unittest

from backend.gtp_io import _decompress_bcfz, _gpx_score_xml, read_gtp, write_gtp


def bcfs(xml):
    """A BCFS directory followed by a two-sector file in reverse disk order."""
    data = bytearray(b'BCFS') + bytearray(5 * 4096)
    struct.pack_into('<I', data, 4 + 4096, 1)
    entry = 4 + 2 * 4096
    struct.pack_into('<I10s', data, entry, 2, b'score.gpif')
    struct.pack_into('<IIII', data, entry + 140, len(xml), 0, 4, 3)
    data[4 + 4 * 4096:] = xml[:4096].ljust(4096, b'\0')
    data[4 + 3 * 4096:4 + 4 * 4096] = xml[4096:].ljust(4096, b'\0')
    return data


def literals(data):
    """Pack an independent BCFZ fixture using literal runs only."""
    bits = []
    for i in range(0, len(data), 3):
        chunk = data[i:i+3]
        bits.append(('000', '010', '001', '011')[len(chunk)])
        bits.extend(f'{c:08b}' for c in chunk)
    payload = ''.join(bits)
    payload += '0' * (-len(payload) % 8)
    return struct.pack('<4sI', b'BCFZ', len(data)) + int(payload, 2).to_bytes(len(payload) // 8, 'big')


XML = b"""<GPIF xmlns="urn:test">
<Tracks><Track id="0"><Instrument ref="s-gtr6"/>
<GeneralMidi><Program>71</Program></GeneralMidi>
<Properties><Property name="Tuning"><Pitches>39 44 49 54 58 63</Pitches></Property></Properties>
</Track><Track id="1"><Instrument ref="drmkt"/></Track></Tracks>
<MasterBars><MasterBar><Time>1/4</Time><Bars>0 1</Bars></MasterBar></MasterBars>
<Bars><Bar id="0"><Voices>0 -1</Voices></Bar><Bar id="1"><Voices>1</Voices></Bar></Bars>
<Voices><Voice id="0"><Beats>0</Beats></Voice><Voice id="1"><Beats>1</Beats></Voice></Voices>
<Beats><Beat id="0"><Notes>0</Notes></Beat><Beat id="1"><Notes>1</Notes></Beat></Beats>
<Notes><Note id="0"><Properties>
<Property name="Fret"><Fret>5</Fret></Property><Property name="String"><String>0</String></Property>
</Properties></Note><Note id="1"><Properties>
<Property name="Element"><Element>10</Element></Property>
<Property name="Variation"><Variation>2</Variation></Property>
</Properties></Note></Notes></GPIF>"""


class GPXTests(unittest.TestCase):
    def test_bcfz_unaligned_back_reference_and_bounds(self):
        # Literal BCF, then S, then three-bit distance=4 and length=4.
        encoded = b'BCFZ' + struct.pack('<I', 8) + bytes.fromhex('684868c94e6480')
        self.assertEqual(_decompress_bcfz(encoded), b'BCFSBCFS')
        for bad in (encoded[:7], encoded[:-1], encoded[:8] + b'\xff' * 5,
                    b'BCFZ' + b'\xff' * 4, b'BCFZ\x07' + encoded[5:]):
            with self.subTest(data=bad), self.assertRaises(ValueError):
                _decompress_bcfz(bad)

    def test_uncompressed_and_compressed_fragmented_score(self):
        xml = XML.ljust(5000)
        raw = bcfs(xml)
        self.assertEqual(_gpx_score_xml(raw), xml)
        for source, name in ((raw, ''), (io.BytesIO(literals(raw)), 'sample.GPX')):
            score = read_gtp(source, filename=name)
            singer, kit = score['tracks']
            self.assertEqual(singer['tuning'], [63, 58, 54, 49, 44, 39])
            self.assertEqual(singer['measures'][0]['beats'][0]['notes'][0]['midi'], 44)
            self.assertTrue(kit['isPercussion'])
            self.assertEqual(kit['measures'][0]['beats'][0]['notes'][0]['midi'], 46)
            self.assertEqual(score['meta']['timeSignature'], {'num': 1, 'den': 4})

    def test_malformed_bcfs_and_missing_score(self):
        data = bcfs(XML.ljust(5000))
        entry = 4 + 2 * 4096
        for offset, value in ((4, 0), (140, 0xffffffff), (148, 5), (152, 4), (152, 0)):
            corrupt = data.copy()
            struct.pack_into('<I', corrupt, entry + offset, value)
            with self.subTest(offset=offset, value=value), self.assertRaises(ValueError):
                read_gtp(corrupt)
        for bad in (b'other', data[:-1], bcfs(b'<bad')):
            with self.assertRaisesRegex(ValueError, 'GP6|BCFS'):
                read_gtp(bad, 'broken.gpx')

    def test_fretted_voices_move_only_the_conflict_and_preserve_pitch(self):
        xml = XML.replace(b'<Voices>0 -1', b'<Voices>0 0').replace(b'<String>0', b'<String>1')
        score = read_gtp(bcfs(xml))
        notes = score['tracks'][0]['measures'][0]['beats'][0]['notes']
        self.assertEqual([n['midi'] for n in notes], [49, 49])
        self.assertEqual(notes[0]['string'], 5)
        self.assertNotEqual(notes[1]['string'], 5)
        self.assertEqual(notes[1]['sourceString'], 5)
        restored = read_gtp(write_gtp(score)[0])
        chord = restored['tracks'][0]['measures'][0]['beats'][0]['notes']
        self.assertEqual([n['midi'] for n in chord], [49, 49])

    def test_multiple_graces_on_one_string_keep_input_order_in_gp5(self):
        score = read_gtp(bcfs(XML))
        beats = score['tracks'][0]['measures'][0]['beats']
        target = beats[0]['notes'][0]
        beats[:0] = [
            {'isRest': False, 'graceNotes': 'BeforeBeat', 'duration': {'value': 32},
             'notes': [{**target, 'fret': fret, 'midi': 39 + fret}]}
            for fret in (4, 2)
        ]
        restored = read_gtp(write_gtp(score)[0])
        actual = restored['tracks'][0]['measures'][0]['beats']
        self.assertEqual([b['notes'][0]['midi'] for b in actual], [43, 41, 44])
        self.assertEqual([b.get('graceNotes') for b in actual], [None, 'BeforeBeat', None])

    def test_optional_real_gpx_pair(self):
        library = Path.home() / 'Desktop' / '贝斯谱'
        persona = library / 'Persona 5 - Life Will Change.gpx'
        project = library / 'Project_1bs.gpx'
        if not all(p.is_file() for p in (persona, persona.with_suffix('.gp'), project)):
            self.skipTest('Local GP6/GP8 comparison files unavailable')

        def pitches(score):
            return [[[sorted(n['midi'] for n in b['notes']) for b in m['beats']]
                     for m in t['measures']] for t in score['tracks']]

        for path, expected in ((persona, (7, 145, 9196)), (project, (1, 157, 765))):
            score = read_gtp(path)
            grid = pitches(score)
            self.assertEqual((len(grid), len(score['measures']),
                              sum(len(b) for track in grid for m in track for b in m)), expected)
            self.assertEqual(grid, pitches(read_gtp(write_gtp(score)[0])))
            if path == persona:
                self.assertEqual(grid, pitches(read_gtp(path.with_suffix('.gp'))))
            else:
                self.assertEqual(score['tracks'][0]['tuning'], [43, 38, 33, 26])


if __name__ == '__main__':
    unittest.main()
