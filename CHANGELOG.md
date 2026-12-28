# majime-import changelog

## v0.1.7

- Keep MP3 files unchanged and reuse identical audio across cards. Multiple clips on a side play in order without storing another copy of the audio. These decks require Majime v0.1.64 or later.
- FFmpeg is no longer required for MP3 audio. Other audio formats still convert to PCM.

## v0.1.6

- APKG imports keep cards with missing audio, play the remaining clips in order, and report each missing file with its first card ID. An otherwise empty side shows `[Missing audio]`.
- Missing or empty media entries in the archive no longer interrupt extraction.

## v0.1.5

- Render formulas and chemistry offline with MathJax 4 and STIX Two Math. Existing databases retain their original formula images.

## v0.1.4

- Import UTF-8 `.txt` files with one card per line. Use `front|back` or `front|back|deck` and escape literal pipes with `\|`.

## v0.1.3

- The ZIP now extracts into one `majime-import/` folder. Run `python3 majime-import input/words.csv` from that folder.
- All conversions report progress on standard error. Remove `--no-progress` from existing commands. The final summary still goes to standard output.

## v0.1.2

- Moved the executable to the root of both the repository and the release ZIP. Run `python3 majime-import input/words.csv` to convert the sample or `python3 majime-import` for usage.
- Moved the conversion libraries into `lib/`. In scripts written for older releases, replace `tools/majime-import` with `majime-import`. Input and output paths stay the same.

## v0.1.1

- Collected the examples and their sources in `input/` in both the repository and the ZIP.
- Made the output path optional. By default, the importer creates a database with the input's base name in `output/` alongside `tools/`. Explicit paths and overwrite protection still work.

## v0.1.0

- Released the importer previously bundled with Majime v0.1.45 as `majime-import-v0.1.0.zip`. Command syntax and database format 2 stayed the same.
- Supported APKG, CSV, and TSV conversion and the `--with-history` option for Anki study history.
- Bundled Node.js, MathJax, and a locally built resvg-js with its sources and licenses for Linux x86_64 (glibc). Math and chemistry work offline.
- Included `words.csv` and the Scientific Discoveries 2026 TSV and source index.
