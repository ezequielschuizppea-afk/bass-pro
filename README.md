# Bass Pro

Bass Pro runs locally in a desktop browser. Flask serves the React editor and the conversion API at [127.0.0.1:5180](http://127.0.0.1:5180).

In local benchmarks on a desktop PC, a complex 6-track GP7/8 score (170+ bars) opened in ~187 ms, and track switches took 12.7–22.7 ms each. With side panels closed, the visible score paper covered 87.50% of a 1440 × 900 viewport and 83.78% at 1024 × 700.

## Start on Windows

Download `BassPro.exe` from GitHub Releases and double-click it to launch immediately (no Python or Node.js required). To run with phone/LAN access enabled, start `BassPro.exe --lan`.

To run from source, double-click `start_bass_pro.bat` (or pass `--no-browser` to skip launching the browser). To rebuild after editing frontend source:

```powershell
Set-Location frontend
npm.cmd run build
Set-Location ..
python run.py --open
```

Stop the server with Ctrl+C in its console. After a frontend rebuild, reload the page. Restart the server after Python changes. Development mode uses `npm.cmd run dev` in `frontend` with the Python server running.

The supplied environment includes Python with Flask, Flask-CORS, PyGuitarPro, PyMuPDF, music21 and NumPy, plus Node and the installed frontend packages. LilyPond PDF import uses fontTools to read embedded Emmentaler glyph names. Optional scan recognition uses RapidOCR, ONNX Runtime and Pillow when installed. The application runs standalone with no external reference project required.

## Editing a score

- Start with **File → New** or **Open**. Type a bar number into the transport counter, jump to a marker or use Home and End. Toggle **Palette** for durations and techniques.
- Select a track in the bottom strip. Use **M** to mute and **S** to solo. Double-click its name to edit instrument, capo or tuning. Enter MIDI pitches in string order, starting at string 1. Check the out-of-range warning after retuning or transposing.
- Open **Mixer**, **Fretboard** or **Keyboard** from the strip. Click the same control to close it. Drag the top edge to resize the drawer or double-click the edge to reset it. Percussion uses drum pads.
- Choose All notation, Staff + TAB, TAB only, Staff only, Jianpu only or Staff + Jianpu. All layers use the same beats. In combined views, click a layer to select its input mode. The status bar shows the mode and current bar duration in quarter notes.
- Double-click a staff position to enter a pitch. Use the fretboard to add notes on different strings, or Shift-click the keyboard to build a chord. Beat details control lyrics, annotations, velocity and technique parameters.
- Use **Bar settings** to set tempo, meter, key, markers, repeats and alternate endings. Meter and key edits continue to the next change. Existing pitched beats keep their durations. Review the bar duration indicator after a meter edit.
- Play from the cursor, adjust levels in the mixer, or set speed, count-in and click before starting. With **Loop** enabled, enter the last bar after the arrow in the counter. Practice loops run in written order. With looping off, playback follows repeats and endings.
- **Save with Ctrl+S before closing or reloading.** This downloads a Bass Pro JSON project. Edits stay in memory until you export. Open the saved JSON to continue working.

### Keyboard controls

| Keys | With the editor focused |
| --- | --- |
| Space / L | Play or pause at the current beat / toggle practice loop |
| Ctrl+1 | Toggle the notation palette when the browser forwards the shortcut |
| Left, right / Tab, Shift+Tab | Move between beats |
| Up, down / Home, End | Change string / jump to first or last bar |
| Enter or Insert / Shift+Enter | Insert a beat / insert a bar |
| Delete or Backspace / Shift+Delete | Remove a note / remove a beat |
| 0–9 in TAB | Enter fret digits within 650 ms of one another |
| A–G on staff / Shift+A–G | Enter a note in the current key / add a chord tone |
| 1–7 or 0 in Jianpu | Enter a scale degree or rest |
| + or − / # or b in Jianpu | Shift octave / raise or lower a semitone |
| [ or ] | Lower or raise a semitone in any input mode |
| . / T | Toggle dot / triplet |
| X, G, H, S, V, M | Dead, ghost, hammer-on or pull-off, slide, vibrato, palm mute |
| E / R / ? | Beat details / bar settings / shortcuts. E and G enter pitches in staff mode |
| Ctrl+C / Ctrl+V | Copy or paste a complete beat in the editor |
| Ctrl+Z / Ctrl+Y or Ctrl+Shift+Z | Undo / redo |
| Ctrl+O / Ctrl+S | Open a file / download JSON |

### Jianpu Studio

Enter a key such as `1=Bb` and meter such as `6/8`. Separate beats with spaces and bars with vertical lines. Prefix a degree with `#` or `b`. Use `'` or `,` for octave shifts, `_` for an eighth note, `.` for a dot, `-` to extend, a tilde to tie, `(1 3 5)` for a chord and `{word}` for lyrics. Check the live preview and any bar-length warnings, then open in the editor or download GP5.

For the reverse direction, select a pitched track and choose **Track to Jianpu**. Changing movable Do re-labels the same pitches. Copy, print or download the resulting text.

### Import PDF

1. Drop a PDF in **Import PDF**. Inspect the original pages and adjust title, meter, tempo, key or the first track's instrument if needed. Try OCR for upright scans of numbered notation or horizontal TAB.
2. Select **Convert and verify**. Click a diagnostic row to see its source page. Compare inferred or repaired rhythms, ties and techniques against the original. The confidence score prioritizes review and is not a probability.
3. Use **View score** to inspect each track. Changing an override invalidates the previous verification. The dialog's GP5 download requires a successful round trip. Open the score in the editor for corrections or other export formats.

Vector import supports Guitar Pro-style TAB with readable fret text, five-line staff with recognizable glyphs or outlines, and text-layer Jianpu. Ambiguous staff groupings, dense polyphony and outlined meter digits need manual review. Scan recognition estimates rhythm from spacing. Five-string scanned TAB needs a staff above it. Scanned staff-only notation is unsupported. See [recognition details and MIT attribution](backend/pdf_engine/reference/README.md).

## Interchange and limits

| Format | Support and caveats |
| --- | --- |
| Bass Pro JSON | Open and save the editable project, including eight-string tracks. |
| GP3, GP4, GP5 | Read and write. Automatic encoding or manual GBK, UTF-8, Shift JIS and Windows-1252. Legacy files allow at most seven strings. GP3 has fewer effects. GP3/4 restrict alternate endings to consecutive passes. |
| GP6 .gpx | Import BCFS and BCFZ containers in memory. The reader extracts `score.gpif` and shares the GP7/8 parser. Compressed and expanded size limits are 64 MiB. |
| GP7/8 .gp | Import only. Uploads allow a 64 MiB file plus multipart overhead. The reader opens only `Content/score.gpif` (64 MiB XML limit) and skips embedded audio. Vocals and keyboards default to staff notation. Explicit TAB uses pitch names for these parts. |
| MIDI | Import and export. Import quantizes to 1/48 of a quarter note. Export follows written order. |
| MusicXML | Import partwise, timewise and compressed MXL files. Export partwise XML. |

For multistaff or multivoice parts, Bass Pro aligns notes by onset on one editable timeline per track. Held notes split into tied continuations where rhythms differ. Separate staff layouts and independent voice editing are unavailable. Keep the JSON project to retain GPIF metadata and tempo ramps. GP5 carries discrete tempo events. Legacy formats limit string assignments to seven simultaneous notes.

Only visible systems and a small buffer are mounted. The Web Audio player uses synthesized GM instrument families and schedules 140 ms ahead every 25 ms. The cursor updates separately from the SVG systems. Manual scrolling temporarily suspends following.

## Reproduce the checks

```powershell
python -m unittest discover -s tests -v
Set-Location frontend
npm.cmd test
npm.cmd run build
Set-Location ..
python tests\browser_check.py
node tests\playback_benchmark.mjs
```

The browser check uses Playwright with local Edge or Chromium, a private server, and a temporary profile under `.runtime`. Local fixture tests automatically skip when external sample libraries are not present. The scheduler benchmark runs silently.

## License and Disclaimer

- Distributed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** — see [LICENSE](LICENSE).
- Third-party dependency licenses (including `PyMuPDF`, `PyGuitarPro`, `chardet`, and the MIT-licensed `pdf-tab-to-gp5` reference engine) are documented in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- This is an **unofficial, independent open-source project**. It is not affiliated with, endorsed by, or sponsored by Arobas Music (Guitar Pro) or Bass Pro Shops. No copyrighted sheet music, PDFs, or audio recordings are bundled with the source code or release binaries; users are responsible for the rights to any files they import.
