"""Produce the West Lake GP5 and independently check its bytes with PyGuitarPro."""
import io
import json
import sys
from pathlib import Path

import guitarpro as gp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.pdf_engine import convert_pdf
from backend.gtp_io import write_gtp

PDF = Path.home() / 'Desktop' / 'pdf-tab-to-gp5' / '痛仰乐队-《西湖》-贝斯.pdf'


def main():
    score, report = convert_pdf(str(PDF), verify=True)
    raw, encoding = write_gtp(score, version=(5, 1, 0))
    song = gp.parse(io.BytesIO(raw), encoding=encoding)
    notes = [note for track in song.tracks for m in track.measures
             for voice in m.voices for beat in voice.beats for note in beat.notes]
    ties = sum(n.type == gp.NoteType.tie for n in notes)
    actual = dict(title=song.title, key=song.key.name, tempo=song.tempo, bars=len(song.measureHeaders),
                  printed=report['notes'], attacks=len(notes)-ties, continuations=ties,
                  events=len(notes), mismatches=report['verification']['mismatches'])
    expected = dict(title='西湖', key='FMajorSharp', tempo=86, bars=85, printed=609,
                    attacks=609, continuations=7, events=616, mismatches=0)
    if actual != expected:
        raise RuntimeError(f'Reference changed. Expected {expected}, got {actual}')
    out = ROOT / 'verification'
    out.mkdir(exist_ok=True)
    (out / '西湖.gp5').write_bytes(raw)
    report.pop('verified', None)
    report.pop('repaired', None)
    report['reopenedFile'] = {**actual, 'encoding': encoding, 'bytes': len(raw)}
    (out / '西湖.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(report['reopenedFile'])
    print(f"Repairs {len(report['rhythmRepairs'])}, unresolved bars {len(report['unresolvedBars'])}")


if __name__ == '__main__':
    main()
