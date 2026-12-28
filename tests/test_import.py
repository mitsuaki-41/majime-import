from contextlib import closing
import csv
import errno
from io import BytesIO
import json
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave
import zipfile
import zlib


ROOT = Path(__file__).resolve().parents[1]


def field(index, data):
    # The test strings are all shorter than 128 bytes.
    return bytes([index * 8 + 2, len(data)]) + data


def red_png():
    # Keep the no-Pillow regression runnable with the system Python.
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    header = struct.pack(">IIBBBBB", 700, 300, 8, 2, 0, 0, 0)
    rows = (b"\x00" + b"\xff\x00\x00" * 700) * 300
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


DAY = 86400
TODAY = 20000 * DAY + 4 * 3600
UTC = TODAY - 9 * 3600  # 04:00 in Japan


def add_history(db, modern):
    # Deliberately use large card IDs unrelated to the target row/queue order.
    if modern:
        db.executescript("CREATE TABLE col(crt); INSERT INTO col VALUES(0);"
                         "CREATE TABLE config(key, val);"
                         "INSERT INTO config VALUES('creationOffset', '-540');")
    else:
        db.executescript("ALTER TABLE col ADD COLUMN crt;"
                         "ALTER TABLE col ADD COLUMN conf;")
        db.execute("UPDATE col SET conf=?", (json.dumps({"creationOffset": -540}),))
    db.execute("UPDATE col SET crt=?", (UTC - 100 * DAY,))
    db.executescript("""
        ALTER TABLE cards ADD COLUMN type INTEGER DEFAULT 0;
        ALTER TABLE cards ADD COLUMN queue INTEGER DEFAULT 0;
        ALTER TABLE cards ADD COLUMN left INTEGER DEFAULT 0;
        ALTER TABLE cards ADD COLUMN odid INTEGER DEFAULT 0;
        ALTER TABLE cards ADD COLUMN odue INTEGER DEFAULT 0;
        ALTER TABLE cards ADD COLUMN data TEXT DEFAULT '';
        CREATE TABLE revlog(id INTEGER PRIMARY KEY,cid,ease,ivl,type,factor);
        UPDATE cards SET type=2,queue=2,due=109 WHERE id=1;
        UPDATE cards SET type=1,queue=3,due=101,left=10002 WHERE id=4;
        UPDATE cards SET type=2,queue=2,due=-10,odid=20,odue=98 WHERE id=5;
        UPDATE cards SET id=id+1700000000000;
    """)
    db.execute("UPDATE cards SET data=? WHERE id=1700000000001",
               (json.dumps({"s": 8.25, "d": 5.5, "lrt": UTC}),))
    db.execute("UPDATE cards SET type=1,queue=1,due=?,left=10001 WHERE id=1700000000002",
               (UTC + 720,))
    db.execute("UPDATE cards SET type=3,queue=1,due=? WHERE id=1700000000003", (UTC + 900,))
    events = [
        (-1, 1, 1, -60, 0, 0), (0, 1, 3, 9, 1, 2500),
        (120, 2, 3, -600, 0, 0), (130, 3, 1, -600, 2, 2500),
        (140, 4, 1, -60, 0, 0), (150, 4, 2, -330, 0, 0),
        (160, 1, 0, 20, 5, 2500), (170, 5, 0, 3, 4, 2500),
        (180, 6, 4, 5, 0, 2500), (190, 6, 0, 0, 4, 0),
        (200, 999, 3, 7, 1, 2500),
    ]
    db.executemany("INSERT INTO revlog VALUES(?,?,?,?,?,?)",
                   [((UTC + delta) * 1000 + 123, 1700000000000 + cid, rating, ivl, kind, factor)
                    for delta, cid, rating, ivl, kind, factor in reversed(events)])


def package(base, modern, history=False, *, first_face=None, image_name="test.png", image=None):
    path = base / "source.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE cards(id, nid, did, ord, due, reps, ivl);
            CREATE TABLE notes(id, mid, flds, tags);
        """)
        templates = [
            (1, 0, "{{Front}}", "{{FrontSide}}<hr id=answer>{{Back}}"),
            (1, 1, "{{Back}}", "{{Front}}"),
            (1, 2, "{{Front}}</br>{{type:Back}}", "{{FrontSide}}<hr>{{type:Back}}"),
            (1, 3, '{{hint:Front}}</br>{{type:text:Back}}<img src="https://example.invalid/image">',
             "{{type:Back}}</br>{{Front}}"),
            (2, 0, "{{cloze:Front}}", "{{cloze:Front}}<br>{{#Back}}{{Back}}{{/Back}}"),
        ]
        if modern:
            db.executescript("""
                CREATE TABLE decks(id,name);
                CREATE TABLE notetypes(id,config);
                CREATE TABLE fields(ntid,ord,name);
                CREATE TABLE templates(ntid,ord,config);
                INSERT INTO fields VALUES(999,0,'Unused');
            """)
            db.execute("INSERT INTO decks VALUES(1,?)", ("Lang\x1fJapanese",))
            for mid in (1, 2):
                db.execute("INSERT INTO notetypes VALUES(?,?)", (mid, bytes([8, mid - 1])))
                db.execute("INSERT INTO fields VALUES(?,0,'Front'),(?,1,'Back')", (mid, mid))
            for mid, index, q, a in templates:
                db.execute("INSERT INTO templates VALUES(?,?,?)",
                           (mid, index, field(1, q.encode()) + field(2, a.encode())))
        else:
            models = {mid: {
                "type": mid - 1,
                "flds": [{"ord": 0, "name": "Front"}, {"ord": 1, "name": "Back"}],
                "tmpls": [{"ord": i, "qfmt": q, "afmt": a}
                          for m, i, q, a in templates if m == mid],
            } for mid in (1, 2)}
            db.execute("CREATE TABLE col(models,decks)")
            db.execute("INSERT INTO col VALUES(?,?)", (json.dumps(models),
                        json.dumps({1: {"name": "Lang::Japanese"}})))
        notes = [
            (1, 1, 'Hello [sound:hello.wav]<img src="test.png">\x1fこんにちは'),
            (2, 1, "red\x1f赤"),
            (3, 2, "I {{c1::love}} {{c2::music::sound}}\x1f好き"),
            (4, 1, "long " * 2000 + "\x1fend"),
            (5, 1, "hello\x1f<b>你好</b>"),
        ]
        if first_face is not None:
            notes[0] = (1, 1, first_face + "\x1fこんにちは")
        db.executemany("INSERT INTO notes VALUES(?,?,?,'')", notes)
        for cid, (nid, ordinal) in enumerate([(1,0), (2,0), (2,1), (3,0), (3,1), (4,0),
                                               (5,2), (5,3)], 1):
            db.execute("INSERT INTO cards VALUES(?,?,1,?,?,15,42)", (cid, nid, ordinal, cid))
        if history:
            add_history(db, modern)
        db.commit()
    audio = BytesIO()
    with wave.open(audio, "wb") as clip:
        clip.setparams((1, 2, 44100, 0, "NONE", ""))
        clip.writeframes(bytes(11000))
    names = {"0": "hello.wav", "1": image_name}
    if modern:
        index = b"".join(field(1, field(1, n.encode())) for n in names.values())
    else:
        index = json.dumps(names).encode()
    members = {"collection.anki21b" if modern else "collection.anki2": path.read_bytes(),
               "media": index, "0": audio.getvalue(), "1": red_png() if image is None else image}
    target = base / "test.apkg"
    with zipfile.ZipFile(target, "w") as archive:
        for name, data in members.items():
            if modern:
                data = subprocess.check_output(["zstd", "-qc"], input=data)
            archive.writestr(name, data)
    return target


MATH_READY = shutil.which("node") and (ROOT / "lib/node_modules/@mathjax/mathjax-stix2-font").is_dir()


class ImportTest(unittest.TestCase):
    def convert(self, source, count):
        target = source.with_suffix(".db")
        command = [sys.executable, ROOT / "majime-import", source, target]
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout, f"{count} new cards -> {target.resolve()}\n")
        lines = result.stderr.splitlines()
        if source.suffix == ".apkg":
            self.assertIn("Extracting collection", lines)
            self.assertIn("Extracting media: 2/2 (100%)", result.stderr)
            self.assertIn("skipped external images", result.stderr)
        self.assertIn(f"Converting cards: 0/{count} (0%)", lines)
        self.assertIn(f"Converting cards: {count}/{count} (100%)", result.stderr)
        self.assertIn("Checking database integrity", lines)
        size = target.stat().st_size
        self.assertIn(f"Writing database (bytes): {size}/{size} (100%)", lines[-1])
        self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
        return closing(sqlite3.connect(target))

    def importer(self):
        with patch.object(sys, "path", [str(ROOT), *sys.path]):
            return runpy.run_path(str(ROOT / "majime-import"))

    def test_default_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("majime-import", "VERSION"):
                shutil.copyfile(ROOT / name, root / name)
            (root / "lib").mkdir()
            for name in ("__init__.py", "schema.sql", "apkg.py", "formula.py", "animation.py"):
                shutil.copyfile(ROOT / "lib" / name, root / "lib" / name)
            source = root / "input" / "My.deck.csv"
            source.parent.mkdir()
            shutil.copyfile(ROOT / "input/words.csv", source)
            command = [sys.executable, "../majime-import", "My.deck.csv"]
            target = root / "output/My.deck.db"
            result = subprocess.run(command, cwd=source.parent, capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout, f"2 new cards -> {target.resolve()}\n")
            original = target.read_bytes()
            result = subprocess.run(command, cwd=source.parent, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("will not overwrite", result.stderr)
            self.assertEqual(target.read_bytes(), original)
            subprocess.run([*command, "custom.db"], cwd=source.parent, check=True, capture_output=True)
            self.assertTrue((source.parent / "custom.db").is_file())

    def test_output_workspace_and_sqlite_full(self):
        tool = self.importer()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "large.tsv"
            source.write_text(("Q" * 16000 + "\tA\n") * 20)
            target = base / "output" / "cards.db"
            small = base / "small"
            small.mkdir()
            connect = sqlite3.connect

            # Simulate a size limit only on the temporary volume without
            # actually filling a shared filesystem.
            def limited(path):
                db = connect(path)
                if small in Path(path).parents:
                    db.execute("PRAGMA max_page_count=32")
                return db

            with patch.object(tempfile, "tempdir", str(small)), patch.object(
                    sqlite3, "connect", limited):
                tool["convert"](source, target, tool["Progress"]())
                with self.assertRaisesRegex(ValueError, "card .*database or disk is full") as err:
                    tool["convert"](source, small / "failed.db", tool["Progress"]())
                hint = tool["storage_hint"](err.exception, small)
                self.assertIn(str(small), hint)
                self.assertIn("GiB free", hint)
            self.assertEqual(list(small.iterdir()), [])
            self.assertEqual(list(target.parent.iterdir()), [target])
            with closing(connect(target)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM cards").fetchone(), (20,))

    def test_publish_without_hard_links(self):
        tool = self.importer()
        publish = tool["publish"]
        progress = tool["Progress"]()
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                os, "link", side_effect=OSError(errno.EPERM, "no hard links")):
            src = Path(tmp) / "new.db"
            dst = Path(tmp) / "deck.db"
            src.write_bytes(b"first")
            publish(src, dst, progress)
            self.assertFalse(src.exists())
            src.write_bytes(b"second")
            with self.assertRaises(FileExistsError):
                publish(src, dst, progress)
            self.assertEqual(dst.read_bytes(), b"first")

    def test_root_command(self):
        result = subprocess.check_output([sys.executable, "majime-import"], cwd=ROOT, text=True)
        self.assertIn("python3 majime-import input/words.csv", result)

    def test_version(self):
        version = (ROOT / "VERSION").read_text().strip()
        output = subprocess.check_output(
            [sys.executable, ROOT / "majime-import", "--version"], text=True)
        self.assertEqual(output.strip(), f"majime-import v{version}")

    def test_history(self):
        for modern in (False, True):
            with self.subTest(modern=modern), tempfile.TemporaryDirectory() as tmp:
                source = package(Path(tmp), modern, history=True)
                target = source.with_name("history.db")
                command = [sys.executable, ROOT / "majime-import", "--with-history",
                           source, target]
                result = subprocess.run(command, env=dict(os.environ, TZ="JST-9"),
                                        capture_output=True, text=True, check=True)
                self.assertIn("8 cards, 7 reviews", result.stdout)
                self.assertIn("Importing review history: 8/8", result.stderr)
                with closing(sqlite3.connect(target)) as db:
                    self.assertEqual(list(db.execute("SELECT * FROM daily ORDER BY day")),
                                     [(19999, 1, 1), (20000, 6, 3)])
                    rows = list(db.execute("SELECT state,last,due,revision FROM card_state ORDER BY id"))
                    self.assertEqual(rows[0][0:3:2], (3, TODAY - 2 * DAY))
                    self.assertEqual(rows[1], (0, 0, 0, 0))  # forgotten, log retained
                    self.assertEqual(rows[4][0:3:2], (1, TODAY + DAY))
                    self.assertEqual(rows[5], (3, TODAY, TODAY + 9 * DAY, 2))
                    self.assertEqual(rows[6], (2, TODAY + 120, TODAY + 720, 1))
                    self.assertEqual(rows[7], (4, TODAY + 130, TODAY + 900, 1))
                    self.assertEqual(db.execute("SELECT stability,difficulty FROM card_state "
                                                "WHERE id=6").fetchone(), (8.25, 5.5))
                    self.assertEqual(db.execute("SELECT stability FROM card_state WHERE id=7")
                                     .fetchone(), (2.3065,))
                    self.assertEqual(list(db.execute(
                        "SELECT answered,rating,first,due FROM reviews WHERE card=6 ORDER BY id")),
                        [(TODAY - 1, 1, 1, TODAY + 59), (TODAY, 3, 0, TODAY + 9 * DAY)])
                    self.assertEqual(db.execute("SELECT count(*) FROM reviews WHERE first=1 "
                                                "AND card=5").fetchone()[0], 1)
                # The exact same source remains a fresh deck without the flag.
                with self.convert(source, 8) as db:
                    self.assertEqual(db.execute("SELECT sum(state) FROM card_state").fetchone(), (0,))
                    self.assertFalse(list(db.execute("SELECT * FROM reviews")))

    def test_history_without_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = package(Path(tmp), True)
            target = source.with_suffix(".db")
            command = [sys.executable, ROOT / "majime-import",
                       "--with-history", source, target]
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertIn("no review history", result.stderr)
            self.assertIn("8 cards, 0 reviews", result.stdout)
            self.assertIn("Converting cards: 8/8 (100%)", result.stderr)
            plain = Path(tmp) / "source.csv"
            plain.write_text("A,B")
            result = subprocess.run(command[:-2] + [plain, plain.with_suffix(".db")],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--with-history requires", result.stderr)
            self.assertFalse(plain.with_suffix(".db").exists())

    def test_packages(self):
        for modern in (False, True):
            with self.subTest(modern=modern), tempfile.TemporaryDirectory() as tmp:
                with self.convert(package(Path(tmp), modern), 8) as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (2,))
                    self.assertEqual([c[1] for c in db.execute("PRAGMA table_info(cards)")],
                                     ["id", "front", "back", "question_audio", "answer_audio"])
                    self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                    rows = db.execute("SELECT front,back FROM cards JOIN card_state USING(id) "
                                      "WHERE state=0 AND last=0 ORDER BY id").fetchall()
                    self.assertEqual(len(rows), 8)
                    self.assertEqual(db.execute("SELECT count(*) FROM reviews").fetchone()[0], 0)
                    self.assertEqual(db.execute("SELECT count(*) FROM tree").fetchone()[0], 3)
                    self.assertEqual(dict(db.execute("SELECT kind,length(data) FROM media")),
                                     {"pcm": 11000, "rgba4444": 163840})
                    self.assertIn("\x1f", rows[0][0])
                    self.assertEqual(rows[0][1], "こんにちは")
                    self.assertEqual(rows[2], ("赤", "red"))
                    self.assertEqual(rows[3], ("I [...] music", "I love music\n好き"))
                    self.assertEqual(rows[4][0], "I love [sound]")
                    self.assertEqual(rows[5][1], "end")
                    self.assertEqual(rows[6], ("hello\n[...]", "你好"))
                    self.assertEqual(rows[7], ("Hint: hello\n[...]", "你好\nhello"))

    def test_progress_includes_warnings_and_keeps_summary_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "remote.csv"
            source.write_text("hello<br><img src='https://example.invalid/a'>,world\n")
            target = source.with_suffix(".db")
            command = [sys.executable, ROOT / "majime-import", source, target]
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout, f"1 new cards -> {target.resolve()}\n")
            self.assertIn("Converting cards: 1/1 (100%)", result.stderr)
            self.assertIn("majime-import: skipped external images (offline): 1", result.stderr)
            self.assertIn("Writing database (bytes)", result.stderr)

    def test_progress_cannot_be_disabled(self):
        result = subprocess.run([sys.executable, ROOT / "majime-import", "--no-progress", "input/words.csv"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("unrecognized arguments: --no-progress", result.stderr)

    def test_failed_card_does_not_report_completion(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "invalid.tsv"
            source.write_text("first\tanswer\nsecond\t\n")
            target = source.with_suffix(".db")
            command = [sys.executable, ROOT / "majime-import", source, target]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn("Converting cards: 0/2 (0%)", result.stderr)
            self.assertNotIn("100%", result.stderr)
            self.assertIn("card 2: empty face", result.stderr)
            self.assertFalse(target.exists())

    def test_apkg_relative_image_paths(self):
        name = "88f068410bc39554d0de787627d3af214bafe9c3.png"
        face = f'<img src="./images/{name}"><img src="{name}"><img src="images%2F{name}">'
        for modern in (False, True):
            with self.subTest(modern=modern), tempfile.TemporaryDirectory() as tmp:
                source = package(Path(tmp), modern, first_face=face, image_name=name)
                with self.convert(source, 8) as db:
                    self.assertEqual(db.execute("SELECT front FROM cards WHERE id=1").fetchone(),
                                     ("\x1f1\n\x1f1\n\x1f1",))
                    self.assertEqual(db.execute("SELECT kind FROM media").fetchall(), [("rgba4444",)])

    def test_missing_apkg_image_keeps_card_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            face = ('<img src="./images/missing.png" alt="diagram">'
                    '<img src="../test.png"><img src="..%2Ftest.png">')
            source = package(Path(tmp), True, history=True, first_face=face)
            target = source.with_suffix(".db")
            result = subprocess.run([sys.executable, ROOT / "majime-import",
                                     "--with-history", source, target], capture_output=True,
                                    text=True, check=True)
            self.assertIn("8 cards, 7 reviews", result.stdout)
            self.assertIn("missing APKG images: 3", result.stderr)
            self.assertIn("card 1700000000001: missing image './images/missing.png'", result.stderr)
            with closing(sqlite3.connect(target)) as db:
                self.assertEqual(db.execute("SELECT front FROM cards WHERE id=6").fetchone(),
                                 ("diagram\n[Missing image]\n[Missing image]",))
                self.assertEqual(db.execute("SELECT count(*) FROM media").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT count(*) FROM reviews WHERE card=6").fetchone(),
                                 (2,))

    def test_missing_apkg_audio_keeps_card_and_history(self):
        for modern in (False, True):
            with self.subTest(modern=modern), tempfile.TemporaryDirectory() as tmp:
                source = package(Path(tmp), modern, history=True,
                                 first_face="[sound:de_Bar.mp3][sound:de_Bar.mp3]")
                target = source.with_suffix(".db")
                result = subprocess.run([sys.executable, ROOT / "majime-import", "--with-history",
                                         source, target], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("8 cards, 7 reviews", result.stdout)
                self.assertIn("missing APKG audio files: 1", result.stderr)
                self.assertEqual(result.stderr.count("card 1700000000001: missing audio 'de_Bar.mp3'"), 1)
                with closing(sqlite3.connect(target)) as db:
                    self.assertEqual(db.execute(
                        "SELECT front,question_audio,back FROM cards WHERE id=6").fetchone(),
                        ("[Missing audio]", None, "こんにちは"))
                    self.assertEqual(db.execute("SELECT count(*) FROM media").fetchone(), (0,))
                    self.assertEqual(db.execute("SELECT count(*) FROM reviews WHERE card=6").fetchone(),
                                     (2,))

    def test_partial_apkg_audio_keeps_available_clips(self):
        with tempfile.TemporaryDirectory() as tmp:
            face = ("Bar [sound:hello.wav][sound:de_Bar.mp3]"
                    "[sound:..%2Fhello.wav][sound:./audio/hello.wav]")
            with self.convert(package(Path(tmp), True, first_face=face), 8) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (3,))
                self.assertEqual(db.execute(
                    "SELECT front,kind,data FROM cards JOIN media ON question_audio=media.id "
                    "WHERE cards.id=1").fetchone(), ("Bar", "audio_list", struct.pack("<II", 1, 1)))
                self.assertEqual(db.execute("SELECT length(data) FROM media WHERE kind='pcm'").fetchall(),
                                 [(11000,)])

    def test_mp3_reuse_and_order_without_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frame = bytes.fromhex("fff364c4") + bytes(140)
            a = frame * 20
            b = b"ID3\x04\x00\x00\x00\x00\x00\x01\x00" + frame * 30
            for name, data in (("a.mp3", a), ("also-a.mp3", a), ("b.mp3", b)):
                (root / name).write_bytes(data)
            source = root / "audio.tsv"
            source.write_text(
                "[sound:a.mp3]\t[sound:b.mp3]\n"
                "[sound:also-a.mp3]\t[sound:a.mp3][sound:b.mp3]\n"
                "[sound:also-a.mp3][sound:b.mp3]\t[sound:b.mp3][sound:a.mp3][sound:b.mp3]\n")
            target = source.with_suffix(".db")
            subprocess.run([sys.executable, ROOT / "majime-import", source, target],
                           env={**os.environ, "PATH": "/nonexistent"}, capture_output=True, check=True)
            with closing(sqlite3.connect(target)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (3,))
                self.assertEqual(db.execute("SELECT kind,data FROM media ORDER BY id").fetchall(), [
                    ("mp3", a), ("mp3", b), ("audio_list", struct.pack("<II", 1, 2)),
                    ("audio_list", struct.pack("<III", 2, 1, 2))])
                self.assertEqual(db.execute(
                    "SELECT question_audio,answer_audio FROM cards ORDER BY id").fetchall(),
                    [(1, 2), (1, 3), (3, 4)])

    def test_apkg_missing_or_empty_archive_member(self):
        for modern in (False, True):
            with self.subTest(modern=modern), tempfile.TemporaryDirectory() as tmp:
                source = package(Path(tmp), modern, first_face="Bar [sound:hello.wav]")
                partial = Path(tmp) / "partial.apkg"
                with zipfile.ZipFile(source) as original, zipfile.ZipFile(partial, "w") as archive:
                    for name in original.namelist():
                        if name != "0":
                            archive.writestr(name, original.read(name))
                    if modern:
                        archive.writestr("0", b"")
                with self.convert(partial, 8) as db:
                    self.assertEqual(db.execute(
                        "SELECT front,question_audio FROM cards WHERE id=1").fetchone(), ("Bar", None))

    def test_gif_animation_without_pillow(self):
        # Two solid 2x2 frames, red followed by green.
        gif = bytes.fromhex("47494638396102000200800000ff000000ff00"
                            "2c0000000002000200000202845100"
                            "2c00000000020002000002028c53003b")
        name = "zeichnen_lernen_schmett.gif"
        for data in (gif, gif.replace(b"GIF89a", b"GIF87a"), red_png()):
            with self.subTest(header=data[:6]), tempfile.TemporaryDirectory() as tmp:
                source = package(Path(tmp), False, first_face=f'<img src="{name}">',
                                 image_name=name, image=data)
                target = source.with_suffix(".db")
                subprocess.run([sys.executable, "-E", "-S", ROOT / "majime-import",
                                source, target], capture_output=True, check=True)
                with closing(sqlite3.connect(target)) as db:
                    tile, = db.execute("SELECT data FROM media WHERE kind='rgba4444'").fetchone()
                    self.assertEqual(tile[80 * 1024 + 448:80 * 1024 + 450], b"\x0f\xf0")
                    self.assertEqual(db.execute("SELECT count(*) FROM cards").fetchone(), (8,))
                    if data.startswith(b"GIF"):
                        self.check_animation(db, (100, 100), 1)
                    else:
                        self.assertFalse(db.execute("SELECT 1 FROM sqlite_master "
                                                    "WHERE name='animations'").fetchone())

    def check_animation(self, db, delays, plays):
        stream, = db.execute("SELECT data FROM animations WHERE id=1").fetchone()
        self.assertEqual(struct.unpack_from("<4sII", stream), (b"MJG2", len(delays), plays))
        pos = 12
        for expected, color in zip(delays, (b"\xff\0\0\xff", b"\0\xff\0\xff")):
            delay, size = struct.unpack_from("<II", stream, pos)
            self.assertEqual(delay, expected)
            pos += 8
            frame = zlib.decompress(stream[pos:pos + size])
            self.assertEqual(len(frame), 1024 + 512 * 160)
            i = frame[1024 + 80 * 512 + 224]
            self.assertEqual(frame[4 * i:4 * i + 4], color)
            self.assertEqual(frame[4 * frame[1024] + 3], 0)
            pos += size
        self.assertEqual(pos, len(stream))

    def test_gif_palette(self):
        indexed = runpy.run_path(str(ROOT / "lib/animation.py"))["indexed_frame"]
        colors = b"".join(bytes((i, 47, 29, 255)) for i in range(256))
        row = colors + colors[:192 * 4] + bytes(64 * 4)
        frame = indexed(row * 160)
        self.assertEqual(frame[:1024], colors)
        self.assertEqual(frame[1024:1280], bytes(range(256)))
        # Scaling/compositing can introduce more than 256 colors, including alpha.
        row = colors + b"\xff\xee\x11\x80" * 128 + bytes(128 * 4)
        frame = indexed(row * 160)
        self.assertEqual(len(frame), 1024 + 512 * 160)
        self.assertEqual(frame[4 * frame[1024 + 400] + 3], 0)
        self.assertEqual(frame[4 * frame[1024 + 300] + 3], 128)

    def test_gif_delays_and_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "timing.tsv"
            source.with_suffix(".gif").write_bytes(bytes.fromhex(
                "47494638396102000200800000ff000000ff00"
                "21ff0b4e45545343415045322e300301000000"
                "21f90400070000002c0000000002000200000202845100"
                "21f90400190000002c00000000020002000002028c53003b"))
            source.write_text('question\t<img src="timing.gif">\n')
            with self.convert(source, 1) as db:
                self.check_animation(db, (70, 250), 0)

    def test_missing_local_media_is_still_an_error(self):
        for media in ('<img src="absent.png">', '[sound:absent.mp3]'):
            with self.subTest(media=media), tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp) / "missing.tsv"
                source.write_text(f"test\t{media}\n")
                target = source.with_suffix(".db")
                result = subprocess.run([sys.executable, ROOT / "majime-import", source, target],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("missing or invalid media", result.stderr)
                self.assertFalse(target.exists())

    def test_images_without_pillow(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "map.png").write_bytes(red_png())
            (base / "flag.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200">'
                '<rect width="400" height="200" fill="#00ff00"/></svg>')
            source = base / "images.tsv"
            source.write_text('<img src="map.png" />\t<img src="flag.svg"/>\n')
            target = source.with_suffix(".db")
            command = [sys.executable, "-E", "-S", ROOT / "majime-import", source, target]
            failed = subprocess.run(command, capture_output=True, text=True,
                                    env=dict(os.environ, PATH=""))
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("map.png requires FFmpeg or Pillow", failed.stderr)
            self.assertNotIn("Traceback", failed.stderr)
            self.assertFalse(target.exists())
            subprocess.run(command, check=True)
            with closing(sqlite3.connect(target)) as db:
                images = db.execute("SELECT data FROM media ORDER BY id").fetchall()
                self.assertEqual(len(images), 2)
                for (data,), color in zip(images, (b"\x0f\xf0", b"\xf0\xf0")):
                    self.assertEqual(len(data), 512 * 160 * 2)
                    row = data[80 * 1024:81 * 1024]
                    self.assertEqual(row[448:450], color)
                    self.assertEqual(row[:40], bytes(40))
                    self.assertEqual(row[896:], bytes(128))

    def test_webp_with_jpeg_name_without_pillow(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # A lossless red 2x2 WebP with a misleading suffix, as in HSK 1-4.
            (base / "photo.jpg").write_bytes(bytes.fromhex(
                "524946461c000000574542505650384c0f0000002f014000000710f58ffe0722a2ff0100"))
            source = base / "webp.tsv"
            source.write_text('question\t<img src="photo.jpg">\n')
            target = source.with_suffix(".db")
            subprocess.run([sys.executable, "-E", "-S", ROOT / "majime-import",
                            source, target], check=True)
            with closing(sqlite3.connect(target)) as db:
                tile, = db.execute("SELECT data FROM media WHERE kind='rgba4444'").fetchone()
                self.assertEqual(tile[80 * 1024 + 448:80 * 1024 + 450], b"\x0f\xf0")

    def test_math_optional(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, PATH=""):
            source = Path(tmp) / "words.tsv"
            source.write_text("$5 and $10\tprices\n")
            with self.convert(source, 1) as db:
                self.assertEqual(db.execute("SELECT front FROM cards").fetchone()[0], "$5 and $10")
            source = Path(tmp) / "math.tsv"
            source.write_text("Q\t\\(2+2\\)\n")
            result = subprocess.run([sys.executable, ROOT / "majime-import", source,
                                     source.with_suffix(".db")], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Node.js", result.stderr)
            self.assertFalse(source.with_suffix(".db").exists())

    @unittest.skipUnless(MATH_READY, "npm ci --prefix lib for MathJax")
    def test_math(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "math.tsv"
            source.write_text(
                "問" + r"\(x<y\)" + "です\t" + r"\[x&lt;y\]" + "\n"
                r"$$\frac{1}{2}$$" + "\t" + r"<anki-mathjax>\ce{H2O}</anki-mathjax>" + "\n"
                r"[latex]x<y[/latex]" + "\t" + r"[$]x<y[/$][$$]x<y[/$$]" + "\n"
                r"\(\notAnActualCommand\)" + "\t" + r"\(x<y\)" + "\n")
            with self.convert(source, 4) as db:
                rows = db.execute("SELECT front,back FROM cards ORDER BY id").fetchall()
                marker = rows[0][1]
                self.assertEqual(rows[0][0], "問\n" + marker + "\nです")
                self.assertEqual(rows[2], (marker, marker + "\n" + marker))
                self.assertEqual(rows[3], (r"\(\notAnActualCommand\)", marker))
                masks = dict(db.execute("SELECT id,data FROM media WHERE kind='math8'"))
                self.assertEqual(len(masks), 3)
                for tag in (marker, *rows[1]):
                    self.assertTrue(tag.startswith("\x1e"))
                    mid, w, h = map(int, tag[1:].split(":"))
                    self.assertTrue(0 < w <= 428 and 0 < h <= 148)
                    self.assertEqual(len(masks[mid]), w * h)
                    self.assertEqual(min(masks[mid]), 0)
                    self.assertGreater(max(masks[mid]), 127)

    @unittest.skipUnless(MATH_READY, "npm ci --prefix lib for MathJax")
    def test_apkg_math(self):
        with tempfile.TemporaryDirectory() as tmp:
            apkg = package(Path(tmp), True, first_face=r"解<br>\[\sqrt{x^2}\]")
            with self.convert(apkg, 8) as db:
                front, back = db.execute("SELECT front,back FROM cards WHERE id=1").fetchone()
                self.assertRegex(front, r"^解\n\x1e\d+:\d+:\d+$")
                self.assertEqual(back, "こんにちは")
                self.assertEqual(db.execute("SELECT count(*) FROM media WHERE kind='math8'").fetchone(), (1,))

    @unittest.skipUnless(MATH_READY, "npm ci --prefix lib for MathJax")
    def test_science_deck(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "Science2026.tsv"
            shutil.copyfile(ROOT / "input/Science2026.tsv", source)
            citations = (ROOT / "input/Science2026.md").read_text().splitlines()
            # The source index translates the questions. Match it by ID and month.
            with source.open(encoding="utf-8", newline="") as stream:
                questions = [row["front"].replace("<br>", "") for row in csv.DictReader(stream, delimiter="\t")]
            self.assertEqual(len(questions), 60)
            with self.convert(source, 60) as db:
                counts = db.execute("SELECT count(*) FROM card_state WHERE state=0 GROUP BY deck")
                self.assertEqual(counts.fetchall(), [(10,)] * 6)
                masks = dict(db.execute("SELECT id,length(data) FROM media WHERE kind='math8'"))
                used = set()
                for cid, front, back in db.execute("SELECT id,front,back FROM cards"):
                    number = f"S{cid:02}"
                    refs = [s for s in citations if s.startswith(f"| {number} | 2026-")]
                    self.assertEqual(len(refs), 1)
                    self.assertEqual(front.replace("\n", ""), questions[cid - 1])
                    self.assertTrue(refs[0].split(" | ")[2].strip())
                    self.assertIn("https://", refs[0])
                    reference = back.split("\n")[-1].split()
                    self.assertEqual(reference[0], number)
                    self.assertEqual(reference[-1].replace(".", "-"), refs[0].split(" | ")[1])
                    self.assertNotIn(r"\[", back)
                    for line in back.split("\n"):
                        if line.startswith("\x1e"):
                            mid, w, h = map(int, line[1:].split(":"))
                            self.assertEqual(masks[mid], w * h)
                            used.add(mid)
                self.assertEqual(used, set(masks))
                self.assertEqual(len(used), 21)

    def test_text_cards(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "Study.TXT"
            source.write_bytes((
                '  "Hello"  |  こんにちは  \r\n \t\r\n'
                'x<y & <b> | [sound:example.wav] | A::B\r\n'
                r'\|x\||absolute value|A::B' '\r\n'
                'worker‟s pay | Cafe\u0301'
            ).encode("utf-8-sig"))
            with self.convert(source, 4) as db:
                rows = db.execute("SELECT front,back,name FROM cards c JOIN card_state s USING(id) "
                                  "JOIN decks d ON s.deck=d.id ORDER BY c.id").fetchall()
                self.assertEqual(rows, [
                    ('"Hello"', 'こんにちは', 'Study'),
                    ('x<y & <b>', '[sound:example.wav]', 'A::B'),
                    ('|x|', 'absolute value', 'A::B'),
                    ('worker‟s pay', 'Café', 'Study'),
                ])
                self.assertEqual(db.execute("SELECT count(*) FROM media").fetchone()[0], 0)

    def test_text_line_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "bad.txt"
            target = source.with_suffix(".db")
            for bad in ("one field", "a|b|c|d", " |b", "a|  ", "a|\x1f1", "x\x00y|z"):
                with self.subTest(bad=bad):
                    source.write_text("a|b\n\n" + bad + "\n", encoding="utf-8")
                    result = subprocess.run([sys.executable, ROOT / "majime-import", source, target],
                                            capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("line 3:", result.stderr)
                    self.assertFalse(target.exists())

    def test_plain_cards(self):
        with tempfile.TemporaryDirectory() as tmp:
            for extension, delimiter in (("csv", ","), ("tsv", "\t")):
                source = Path(tmp) / f"sample-{extension}.{extension}"
                with source.open("w", encoding="utf-8-sig", newline="") as output:
                    writer = csv.writer(output, delimiter=delimiter)
                    writer.writerow(["front", "back", "deck"])
                    writer.writerow([])
                    writer.writerow(["line 1\nline 2", "one, two", "A::B"])
                    writer.writerow(["朝", "morning"])
                with self.convert(source, 2) as db:
                    self.assertEqual(db.execute("SELECT front,back FROM cards ORDER BY id").fetchall(),
                                     [("line 1\nline 2", "one, two"), ("朝", "morning")])
                    self.assertEqual(db.execute("SELECT count(*) FROM decks").fetchone()[0], 3)


if __name__ == "__main__":
    unittest.main()
