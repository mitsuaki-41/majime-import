"""Read legacy JSON and current Zstandard/protobuf deck packages directly."""
from contextlib import closing
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import zipfile


def protobuf(data):
    """Read the scalar and byte fields used by the package metadata."""
    pos = 0

    def integer():
        nonlocal pos
        result = 0
        for shift in range(0, 70, 7):
            if pos >= len(data):
                break
            byte = data[pos]
            pos += 1
            result |= (byte & 127) << shift
            if byte < 128:
                return result
        raise ValueError("invalid protobuf integer")

    while pos < len(data):
        tag = integer()
        wire = tag & 7
        if wire == 0:
            value = integer()
        else:
            length = integer() if wire == 2 else {1: 8, 5: 4}.get(wire)
            if length is None or pos + length > len(data):
                raise ValueError("invalid protobuf field")
            value = data[pos:pos + length]
            pos += length
        yield tag >> 3, value


def metadata(db, modern):
    if not modern:
        models, decks = db.execute("SELECT models,decks FROM col").fetchone()
        names = {int(k): v["name"] for k, v in json.loads(decks).items()}
        types = {}
        for key, model in json.loads(models).items():
            fields = {f["ord"]: f["name"] for f in model["flds"]}
            templates = {t["ord"]: (t["qfmt"], t["afmt"]) for t in model["tmpls"]}
            types[int(key)] = (fields, templates, model["type"] == 1)
        return names, types

    names = {i: n.replace("\x1f", "::") for i, n in db.execute("SELECT id,name FROM decks")}
    types = {i: ({}, {}, dict(protobuf(config)).get(1) == 1)
             for i, config in db.execute("SELECT id,config FROM notetypes")}
    for mid, index, name in db.execute("SELECT ntid,ord,name FROM fields WHERE ntid IN (SELECT id FROM notetypes)"):
        types[mid][0][index] = name
    for mid, index, config in db.execute("SELECT ntid,ord,config FROM templates WHERE ntid IN (SELECT id FROM notetypes)"):
        fields = dict(protobuf(config))
        types[mid][1][index] = (fields[1].decode(), fields[2].decode())
    return names, types


CLOZE = re.compile(r"{{c(\d+)::(.*?)(?:::(.*?))?}}", re.S)
SECTION = re.compile(r"{{([#^])([^{}]+)}}((?:(?!{{[#^/]).)*?){{/\2}}", re.S)


def render(template, fields, ordinal, answer):
    def section(match):
        key = match[2].strip()
        present = bool(fields.get(key, "").strip())
        return match[3] if present == (match[1] == "#") else ""

    def cloze(match):
        if answer or int(match[1]) != ordinal + 1:
            return match[2]
        return "[" + (match[3] or "...") + "]"

    def field(match):
        parts = [part.strip() for part in match[1].split(":")]
        name = parts.pop()
        if name == "FrontSide":
            return ""  # Majime displays the question separately.
        if name not in fields:
            raise ValueError(f"unsupported field {name!r}")
        text = fields[name]
        for operation in reversed(parts):
            if operation == "cloze":
                text = CLOZE.sub(cloze, text)
            elif operation == "text":
                text = re.sub("<[^>]*>", "", text)
            elif operation == "type":
                # Majime uses self-grading. Keep the expected answer on the back.
                if not answer:
                    text = "[...]"
            elif operation == "hint":
                if text.strip():
                    text = "Hint: " + text.strip()
            else:
                raise ValueError(f"unsupported filter {operation!r}")
        return text

    while SECTION.search(template):
        template = SECTION.sub(section, template)
    return re.sub(r"{{([^{}]+)}}", field, template)


CARD_SOURCE = " FROM cards c JOIN notes n ON n.id=c.nid"


def cards(db, modern):
    decks, types = metadata(db, modern)
    sql = "SELECT c.id,c.did,c.ord,n.mid,n.flds,n.tags" + CARD_SOURCE + " ORDER BY c.due,c.id"
    for cid, did, ordinal, mid, values, tags in db.execute(sql):
        try:
            field_names, templates, cloze = types[mid]
            data = values.split("\x1f")
            fields = {name: data[index] for index, name in field_names.items()}
            deck = decks[did]
            fields.update(Deck=deck, Subdeck=deck.split("::")[-1], Tags=tags.strip())
            q, a = templates[0 if cloze else ordinal]
            yield cid, deck, render(q, fields, ordinal, False), render(a, fields, ordinal, True)
        except (KeyError, IndexError, ValueError) as exc:
            raise ValueError(f"card {cid}: {exc}") from exc


def unpack(archive, name, target, compressed):
    with archive.open(name) as source, target.open("xb") as output:
        if compressed:
            # Feed a regular file to zstd so ZipFile handles deflated members too.
            import tempfile
            with tempfile.TemporaryFile() as packed:
                shutil.copyfileobj(source, packed)
                packed.seek(0)
                subprocess.run(["zstd", "-qd", "-c"], stdin=packed, stdout=output, check=True)
        else:
            shutil.copyfileobj(source, output)


def read_package(package, tmp, progress):
    progress.start("Extracting collection")
    root = Path(tmp)
    media = root / "media"
    media.mkdir()
    with zipfile.ZipFile(package) as archive:
        members = {entry.filename: entry.file_size for entry in archive.infolist()}
        member = next((n for n in ("collection.anki21b", "collection.anki21", "collection.anki2")
                       if n in members), None)
        if not member:
            raise ValueError("missing deck collection")
        modern = member == "collection.anki21b"
        path = root / "collection.sqlite"
        unpack(archive, member, path, modern)
        if members.get("media"):
            progress.start("Reading media index")
            index = root / "index"
            unpack(archive, "media", index, modern)
            if modern:
                entries = [dict(protobuf(v)) for k, v in protobuf(index.read_bytes()) if k == 1]
                files = {str(i): entry[1].decode() for i, entry in enumerate(entries)}
            else:
                files = json.loads(index.read_text(encoding="utf-8"))
            if files:
                progress.start("Extracting media", len(files))
            for done, (key, name) in enumerate(files.items(), 1):
                if (not key.isdecimal() or not name or name in (".", "..")
                        or "/" in name or "\\" in name or "\x00" in name):
                    raise ValueError("invalid media entry")
                # Some indexes list files absent from the ZIP. Report them
                # only when a card actually references the missing media.
                if members.get(key):
                    unpack(archive, key, media / name, modern)
                progress.update(done)
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        progress.start("Counting cards")
        total, = db.execute("SELECT count(*)" + CARD_SOURCE).fetchone()
        progress.start("Converting cards", total)
        yield from cards(db, modern)
