# PDF recognition sources and limitations

Bass Pro adapts the geometry measurements, beam interpolation, metronome and
measure-number observations, and duration fitting approach from
**pdf-tab-to-gp5** (2026, MIT). The original license is in [LICENSE](LICENSE).
The external reference project is unnecessary at runtime.

* `../gp5_parser.py` maps SMuFL symbols. `../gp7_parser.py` recognizes
  outlined noteheads, rests, accidentals and beams in staff-space units.
  TAB-only import reads stems and dots beneath the strings, including
  outlined 1/4, 2/4 and 4/4 signatures and printed Drop D hints.
* `../extract.py` joins PyMuPDF trace IDs to fontTools glyph names in
  Emmentaler subsets. `../staff_parser.py` resolves clefs and accidentals,
  merges simultaneous onsets and assigns TAB positions. Shortened sustains and
  consecutive grace notes in dense polyphony should be reviewed manually.
* `../geometry.py`, `../events.py` and `../vector.py` associate systems, labels,
  chord onsets, TAB positions and techniques without mutating parser globals.
  Known printed number gaps after empty measures expand multimeasure rests.
  Repeated measure numbers, a shared system barline or different string counts
  distinguish simultaneous tracks from successive systems.
* `../rhythm.py` uses a 192-unit quarter-note grid. It reports unresolved
  pickups and preserves explicit dots and triplets during repair. The confidence
  fields are review priorities based on inferred events and repair status.
* `../converter.py` writes real GP5 bytes with Bass Pro's interchange module and
  re-reads them. This verifies serialization, not agreement with the PDF.
  Printed fret counts exclude tie continuations without a second TAB number.
  Eight-string scores remain editable, but legacy GP5 cannot encode string 8.
* `../ocr_fallback.py` uses the local RapidOCR recognition model via ONNX Runtime
  and Pillow on upright scans. `../ocr_tab.py` segments frets on horizontal
  rules and estimates durations from the onset spacing. Five-string OCR
  requires a staff above the TAB. Scanned standard notation, skew correction,
  and OCR of arbitrary music glyphs require an OMR
  system. Vector recognition still depends on visible glyphs and geometry.
  Use meter and tuning overrides for outlined time digits or ambiguous
  instruments. Verify polyphonic, unnumbered, or unusually laid out music
  manually.

Run `python -m unittest discover -s tests -p "test_pdf*.py" -v` from
the workspace root. Local fixture tests skip cleanly when external reference PDFs are absent.
