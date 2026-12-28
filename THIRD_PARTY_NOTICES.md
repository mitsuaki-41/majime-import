# majime-import licenses

The [MIT License](LICENSE) covers the original majime-import code, documentation, and sample material. Third-party libraries are subject to the terms below. Rights to decks and media imported by users remain with their respective owners.

## Math rendering

The Linux x86_64 release ZIP includes the following components. All paths are relative to the extracted `majime-import/` folder.

- [Node.js v24.24.0](https://nodejs.org/dist/v24.24.0/) is the official Linux x64 executable. See `lib/runtime/LICENSE` for the copyright notices and full license texts for Node.js and its bundled libraries.
- [MathJax 4.1.3](https://github.com/mathjax/MathJax-src/tree/4.1.3) and the [STIX2 SVG font package 4.1.3](https://www.npmjs.com/package/@mathjax/mathjax-stix2-font/v/4.1.3) are from The MathJax Consortium. See the Apache License 2.0 in `lib/node_modules/@mathjax/src/LICENSE`. In the ZIP, majime-import changes the default font mapping in `@mathjax/src/cjs/package.json` to STIX2.
- The underlying [STIX Two Math](https://github.com/stipub/stixfonts) outlines are by the STIX Fonts Project Authors. See `lib/STIX-OFL.txt` for the SIL Open Font License 1.1.
- [mhchemParser 4.2.1](https://github.com/mhchem/mhchemParser) is by Martin Hensel. See the Apache License 2.0 in `lib/node_modules/mhchemparser/LICENSE.txt`.
- We build the Rust portions of [resvg-js 2.6.2](https://github.com/thx/resvg-js/tree/9ca058462ac529120c8cc84ddcd6fef644cc5406) and [resvg and usvg](https://github.com/zimond/resvg/tree/3495d8705b302d6d266748516973606ca9657906) for Linux x86_64. We modified `resvg-js/Cargo.toml` for majime-import to specify the dependencies needed on Linux and use a local copy of the resvg source. The MPL 2.0 sources, modified manifest, and `Cargo.lock` are in `lib/runtime/resvg-source.tar.xz`. The JS wrapper and full MPL 2.0 text are in `lib/node_modules/@resvg/resvg-js/`.
- See `lib/resvg-notices.txt` for Rust dependencies and licenses, `lib/runtime/COPYRIGHT-library.html` for Rust standard library notices, and `lib/runtime/Unicode-LICENSE` for the Unicode license.
