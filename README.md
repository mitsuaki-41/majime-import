# majime-import

Convert Anki decks (`.apkg`), plain text (`.txt`), CSV, and TSV files into standalone `.db` files for [Majime](https://github.com/mitsuaki-41/Majime) on PSP. No Anki installation is required.

## Try the sample

1. Download the [Linux x86_64 ZIP](https://github.com/mitsuaki-41/majime-import/releases) and extract it.
2. Open a terminal in the extracted `majime-import/` folder. The two-card example requires only Python 3.

   ```sh
   python3 majime-import input/words.csv
   ```

3. Quit Majime and copy `output/words.db` to `PSP/GAME/Majime/db/` on the Memory Stick.
4. Launch Majime and select **Start → English → Study**.

Place source files in `input/`. The importer saves each deck in `output/` under the same base name. It refuses to overwrite existing files. To choose a different destination, add an output path as the second argument.

## Import from Anki

Export a deck with media and save it as `input/English.apkg`. To keep review history and due dates, include scheduling information in the export and use `--with-history`.

```sh
python3 majime-import --with-history input/English.apkg
```

Omit `--with-history` to start fresh. Imports cannot merge with study history already recorded on the PSP.

If the APKG lacks an audio file, the importer keeps the card and any remaining clips. An otherwise empty side shows `[Missing audio]`. The conversion log lists each missing file and the first card ID that references it.

## Write a plain text deck

Save `input/vocab.txt` as UTF-8. Write one card per line without a header. Use `front|back` or `front|back|deck`.

```text
morning|朝
evening|夕方|English::Time
\|x\||absolute value of x|Math
```

Run `python3 majime-import input/vocab.txt` to create `output/vocab.db`. Cards without a deck name go into `vocab`.

Blank lines and spaces around fields are ignored. Write `\|` for a literal pipe. Quotes and markup stay as typed. Use CSV or TSV for multiline cards, media, or rendered formulas.

## Write a CSV or TSV

Use UTF-8 with a question, an answer, and an optional deck name. Use `::` for subdecks.

```csv
front,back,deck
morning,朝,English::Time
evening,夕方,English::Time
```

Keep media beside the source file. Use `<img src="moon.png">` for images and `[sound:moon.wav]` for audio.

## Additional requirements

| Content | Tools |
|---|---|
| Compressed Anki exports | `zstd` |
| PNG, JPEG, GIF | Pillow or FFmpeg |
| SVG | FFmpeg with librsvg |
| MP3 | Python 3 |
| Other audio | FFmpeg |

Use Majime v0.1.64 or later for decks with MP3 or multiple clips on one side. The importer keeps original MP3 files, stores identical clips once, and preserves playback order.

The Linux x86_64 release bundles Node.js and MathJax 4 with STIX Two Math for offline formulas such as `\(E=mc^2\)`. The bundled runtime requires glibc 2.28 or later and a compatible libstdc++. See the [science deck](input/Science2026.tsv) for more examples.

[Build from source](https://github.com/mitsuaki-41/majime-import/blob/HEAD/docs/development.md) · [MIT License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
