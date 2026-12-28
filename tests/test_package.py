"""Verify the standalone Linux distribution and its offline math runtime."""
import hashlib
from io import BytesIO
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile


VERSION = Path("VERSION").read_text().strip()
PREFIX = "majime-import/"
ADDON = PREFIX + "lib/node_modules/@resvg/resvg-js/resvgjs.linux-x64-gnu.node"


class PackageTests(unittest.TestCase):
    def test_layout(self):
        with ZipFile(f"build/majime-import-v{VERSION}.zip") as archive:
            self.assertTrue(all(name.startswith(PREFIX) for name in archive.namelist()))
            paths = [name[len(PREFIX):] for name in archive.namelist()]
            self.assertEqual({p.split("/")[0] for p in paths}, {
                "README.md", "CHANGELOG.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "VERSION",
                "majime-import", "requirements.txt", "lib", "input", "output",
            })
            examples = {"input/words.csv", "input/Science2026.tsv", "input/Science2026.md"}
            self.assertEqual({n for n in paths if n.startswith("input/")}, examples)
            self.assertEqual([n for n in paths if n.startswith("output/")], ["output/"])
            for path in ("README.md", "CHANGELOG.md", "VERSION", "THIRD_PARTY_NOTICES.md",
                         "majime-import", "requirements.txt", "lib/__init__.py", "lib/schema.sql",
                         "lib/formula.py", "lib/mathjax.cjs", "lib/package.json",
                         "lib/package-lock.json", *examples):
                self.assertEqual(archive.read(PREFIX + path), Path(path).read_bytes())

    def test_resvg_notices(self):
        with ZipFile(f"build/majime-import-v{VERSION}.zip") as archive:
            self.assertEqual(archive.read(ADDON), Path("build/resvg/target/release/libresvg_js.so").read_bytes())
            self.assertFalse(any("@resvg/resvg-js-linux-" in n for n in archive.namelist()))
            bundle = archive.read(PREFIX + "lib/runtime/resvg-source.tar.xz")
            with tarfile.open(fileobj=BytesIO(bundle), mode="r:xz") as sources:
                for name in ("Cargo.lock", "Cargo.toml", "about.toml"):
                    self.assertEqual(sources.extractfile("resvg-js/" + name).read(),
                                     Path("scripts/resvg", name).read_bytes())
                for name in ("resvg-js/src/lib.rs", "resvg-js/build.rs", "resvg-js/LICENSE",
                             "resvg/crates/resvg/src/lib.rs", "resvg/crates/usvg/src/lib.rs"):
                    self.assertTrue(sources.extractfile(name).read())
            notices = archive.read(PREFIX + "lib/resvg-notices.txt")
            self.assertIn(b"9ca058462ac529120c8cc84ddcd6fef644cc5406", notices)
            self.assertIn(b"3495d8705b302d6d266748516973606ca9657906", notices)
            text = notices.replace(b"\r\n", b"\n")
            self.assertIn(Path("scripts/resvg/napi-LICENSE").read_bytes().strip(), text)
            self.assertNotIn(b"<copyright holders>", text)
            for package in (b"resvg", b"usvg", b"tiny-skia", b"napi", b"napi-derive", b"napi-build",
                            b"fontdb", b"ttf-parser", b"rustybuzz", b"fontconfig-parser"):
                self.assertIn(b"\n" + package + b" v", text)
            start = text.index(b"MIT License\n\nCopyright (c) 2021 Riey")
            license_text = text[start:].split(b"\n\n---", 1)[0]
            self.assertEqual(hashlib.sha256(license_text + b"\n").hexdigest(),
                             "f421b8e542226295b847c1503204b08051bfd48150c645f065a41b06b60671ad")
            self.assertEqual(notices, Path("lib/resvg-notices.txt").read_bytes())

    def test_offline_math(self):
        with ZipFile(f"build/majime-import-v{VERSION}.zip") as archive, TemporaryDirectory() as tmp:
            root = Path(tmp) / PREFIX
            for name in ("THIRD_PARTY_NOTICES.md", "lib/runtime/LICENSE", "lib/resvg-notices.txt",
                         "lib/runtime/Unicode-LICENSE", "lib/runtime/COPYRIGHT-library.html",
                         "lib/node_modules/@mathjax/src/LICENSE", "lib/STIX-OFL.txt",
                         "lib/node_modules/mhchemparser/LICENSE.txt",
                         "lib/node_modules/@resvg/resvg-js/LICENSE"):
                self.assertTrue(archive.read(PREFIX + name).strip())
            self.assertEqual([n for n in archive.namelist() if n.endswith(".node")],
                             [ADDON])
            self.assertFalse(any("/npm/" in n or "/.bin/" in n for n in archive.namelist()))
            self.assertFalse(any("mathjax-newcm-font/" in n for n in archive.namelist()))
            node = archive.getinfo(PREFIX + "lib/runtime/node")
            mode = (node.external_attr >> 16) & 0o777
            self.assertTrue(mode & 0o100)
            archive.extractall(tmp)
            self.assertEqual(list(Path(tmp).iterdir()), [root])
            version = subprocess.check_output([sys.executable, "majime-import", "--version"],
                                              cwd=root, text=True)
            self.assertEqual(version.strip(), f"majime-import v{VERSION}")
            # Python's zipfile discards permissions even when stored correctly.
            (Path(tmp) / node.filename).chmod(mode)
            (root / "chem.tsv").write_text(
                r"Water" + "\t" + r"\(\ce{H2O}\)" + "\n"
                r"\(x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}\)" + "\t" + r"\(x<y+\text{ɝɫ}☒\)" + "\n",
                encoding="utf-8")
            (root / "input/vocab.txt").write_text("morning|朝\nevening|夕方|Time\n", encoding="utf-8")
            self.assertTrue((root / "output").is_dir())
            for source, count, masks in (("input/words.csv", 2, 0), ("input/vocab.txt", 2, 0),
                                         ("input/Science2026.tsv", 60, 21),
                                         ("chem.tsv", 2, 3)):
                db = root / "output" / (Path(source).stem + ".db")
                result = subprocess.run(
                    [sys.executable, "-S", "majime-import", source], cwd=root,
                    env={"PATH": "/nonexistent", "HOME": tmp, "LC_ALL": "C.UTF-8"},
                    check=True, timeout=60, capture_output=True, text=True)
                self.assertIn(f"Converting cards: {count}/{count} (100%)", result.stderr)
                self.assertIn("Writing database (bytes)", result.stderr)
                self.assertIn(f"{count} new cards ->", result.stdout)
                self.assertTrue(db.is_file())
                with sqlite3.connect(db) as conn:
                    self.assertEqual(conn.execute("PRAGMA user_version").fetchone(), (2,))
                    self.assertEqual(conn.execute("SELECT count(*) FROM cards").fetchone(), (count,))
                    self.assertEqual(conn.execute("SELECT count(*) FROM media WHERE kind='math8'").fetchone(),
                                     (masks,))
                    if source == "chem.tsv":
                        # STIX2 at 20 px/em, including a dynamically loaded glyph range.
                        front, back = conn.execute("SELECT front,back FROM cards WHERE id=2").fetchone()
                        self.assertRegex(front, r"^\x1e\d+:182:50$")
                        self.assertTrue(back.startswith("\x1e"))

    def test_licenses(self):
        with ZipFile(f"build/majime-import-v{VERSION}.zip") as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read(PREFIX + "LICENSE"), Path("LICENSE").read_bytes())


if __name__ == "__main__":
    unittest.main()
