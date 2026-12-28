# Building and testing majime-import

[User guide](../README.md) · [Licenses](../THIRD_PARTY_NOTICES.md)

## Run from source

Run `python3 majime-import input/words.csv` from the repository root to create `output/words.db`. The release script `scripts/package.py` names each example to include in the ZIP. The importer runs independently of the PSP app source and PSPDEV.

Image, audio, and APKG tests need Python 3, zstd, and FFmpeg with librsvg support. Pillow is optional. Follow the setup below to include math tests.

## Package the Linux x86_64 release

Install Rust and Cargo (tested with 1.100.1), a C compiler, binutils, and dpkg-deb. On Linux x86_64 with glibc, extract the [official Node.js v24.24.0 Linux x64 archive](https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.xz) and put its `bin/` first on PATH. The build checks the SHA-256 hashes of `bin/node` and `LICENSE` from that archive. When upgrading Node.js, review the hashes in `scripts/package.py` and the bundled license.

```sh
export PATH=/path/to/node-v24.24.0-linux-x64/bin:$PATH
cargo install cargo-about --version 0.9.3 --locked
npm ci --prefix lib --ignore-scripts --omit=optional
make resvg
make test
make test-package
```

`make package` creates `build/majime-import-v<version>.zip`. The `make test-package` target builds and extracts the ZIP, converts the science deck and a chemical formula using only the bundled math runtime, and checks the license and source files. Attach the tested ZIP to GitHub Releases. The ZIP contains a single `majime-import/` directory. Its `VERSION` file matches the one at the repository root. All paths below are relative to the project directory.

## Build the math renderer

`make package` calls `make resvg`. After installing Node.js and the npm packages above, run `make resvg` to use the local binary in source-tree tests as well. Only the person building the library needs Rust.

1. `scripts/resvg/build.py` downloads pinned commits of resvg-js and resvg and the Debian glibc 2.28 files needed for linking. It verifies SHA-256 hashes and caches downloads in `build/resvg/cache/`. The system glibc stays intact.
2. The script installs the Linux manifest and lockfile from `scripts/resvg/` into `build/resvg/source/resvg-js/`. This omits dependencies unused on Linux, such as woff2 for WebAssembly. After `cargo fetch --locked` it builds with `--frozen`. The result is `build/resvg/resvgjs.linux-x64-gnu.node`, placed beside the JS wrapper in the ZIP.
3. The script groups the `cargo-about` JSON report by license and checks names and versions against `cargo tree` on Linux. It distinguishes ordinary dependencies from build-only dependencies and procedural macros. The dependency list does not measure how much code survives linking.
4. To rebuild on your system, extract `lib/runtime/resvg-source.tar.xz` inside the unpacked `majime-import/` folder and run `cargo build --release --locked` in `resvg-js/`. To reproduce the release's glibc linking and license generation, use `make resvg` in the repository.

To update a dependency, run `cargo update -p PACKAGE_NAME` in `build/resvg/source/resvg-js/`. Review the changes and copy `Cargo.lock` back to `scripts/resvg/`. After `make resvg`, review `build/resvg/resvg-notices.txt` and copy it to `lib/resvg-notices.txt`. The package tests compare both copies.

The published napi crates lack license text. We checked the [napi-rs license](https://github.com/napi-rs/napi-rs/blob/f2178312d0e3e07beecc19836b91716a229107d3/LICENSE) at the commits in their `.cargo_vcs_info.json` files and saved the shared text in `scripts/resvg/napi-LICENSE`. Repeat this check when updating napi crates. For adler32, use the license shipped with the crate.

## Database format

On Linux, majime-import reads TXT, CSV, TSV, and APKG files directly. `lib/apkg.py` handles legacy JSON and modern Zstandard and Protocol Buffers packages and expands standard templates. All cards start as new by default. With `--with-history`, `lib/history.py` also imports APKG reviews and current scheduling state. There is no sync back to Anki.

The [schema](../lib/schema.sql) starts with `PRAGMA user_version` set to 2. Decks containing `mp3` or `audio_list` rows use version 3 to prevent older players from treating compressed bytes as PCM. Database versions are independent of both release numbers. For format changes, check [Majime](https://github.com/mitsuaki-41/Majime)'s reader, migration logic, and test schema. In the PSP repository, run `make test-compat IMPORTER=/path/to/majime-import` to verify saving an answer and reopening an actual converted database.

## Card audio

The importer checks the MPEG Layer III header after optional ID3v2 tags. A matching file goes into `media` as `mp3`, including its original metadata. Other formats become 44.1 kHz signed 16-bit little-endian mono `pcm`. Each kind uses SHA-256 of the stored bytes to reuse identical clips across filenames.

A single sound refers directly to its media ID. Multiple sounds refer to an `audio_list` containing little-endian 32-bit media IDs in playback order. Lists can mix PCM and MP3 and repeat clips, but cannot contain other lists. The PSP reads one clip at a time.

## Import study history

The importer walks Anki's [revlog](https://github.com/ankitects/anki/blob/main/rslib/src/revlog/mod.rs) in card ID and answer order. It maps the original Anki IDs to IDs issued during conversion without holding the full history in memory. Manual rescheduling and other operations without an answer do not count as reviews. The first learning event sets `first` and updates daily counts. For learning states and due dates that history alone cannot reconstruct, the importer gives priority to Anki's [cards table](https://github.com/ankitects/anki/blob/main/rslib/src/card/mod.rs). It converts days since collection creation or Unix timestamps in seconds to local time in Majime.

The importer recalculates stability and difficulty from history with the weights in Majime's `src/core/fsrs.c`. It prefers [FSRS values stored by Anki](https://github.com/ankitects/anki/blob/main/rslib/src/storage/card/data.rs) when present. For a reviewed card with neither stored values nor review history, it uses the interval for stability and 5 for difficulty.

## Math

On the first formula, `lib/formula.py` launches the bundled `lib/runtime/node`. A source checkout without the binary uses `node` from PATH. `lib/mathjax.cjs` converts TeX to SVG using MathJax 4 with the base, ams, and mhchem packages. The STIX2 SVG font loads additional glyph ranges locally on demand. The ZIP maps MathJax's default font to STIX2 so it can omit New Computer Modern. Formulas start at 20 px/em and shrink to fit 428 × 148 pixels. Below 8 px/em the importer keeps the original text. The importer stores a one-byte alpha mask per pixel as `math8` in `media` and reuses identical formulas across sides and cards. Each formula occupies its own line with the control byte `0x1E` followed by the media ID, width, and height as colon-separated integers. Images and GIFs still use `0x1F`.
