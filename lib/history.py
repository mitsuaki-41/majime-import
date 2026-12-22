"""Translate Anki scheduling into the existing Majime v1 tables, on Linux only."""
from contextlib import closing
from datetime import datetime
import json
import math
import sqlite3
import sys


DAY = 86400
ROLLOVER = 4 * 3600
EPOCH = datetime(1970, 1, 1)
NEW, LEARN_ONE, LEARN_TWO, REVIEW, RELEARN = range(5)


def local_seconds(stamp):
    # The PSP stores civil seconds, without an offset. Apply the offset at the
    # event, not today's offset (which may differ due to daylight saving).
    return int((datetime.fromtimestamp(stamp) - EPOCH).total_seconds())


def study_day(seconds):
    return (seconds - ROLLOVER) // DAY


def day_start(day):
    return day * DAY + ROLLOVER


def json_dict(raw):
    if raw:
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                return obj
        except (ValueError, TypeError):
            pass
    return {}


def columns(db, table):
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def creation_day(db):
    fields = columns(db, "col")
    if "crt" not in fields:
        return None
    query = "SELECT crt" + (",conf" if "conf" in fields else "") + " FROM col"
    row = db.execute(query).fetchone()
    if not row or not row[0]:
        return None
    offset = json_dict(row[1]).get("creationOffset") if len(row) > 1 else None
    if {"key", "val"} <= columns(db, "config"):
        entry = db.execute("SELECT val FROM config WHERE key='creationOffset'").fetchone()
        if entry:
            offset = json.loads(entry[0])
    # Anki specifies minutes west of UTC at collection creation.
    if isinstance(offset, int) and abs(offset) < 1440:
        return (row[0] - 60 * offset) // DAY
    return local_seconds(row[0]) // DAY


def fsrs_memory(memory, rating, day):
    """Replay the stability/difficulty part of src/core/fsrs.c with default weights."""
    if memory is None:
        s = (0.212, 1.2931, 2.3065, 8.2956)[rating - 1]
        d = 7.4133 - math.exp(0.8334 * (rating - 1))
    else:
        s, d, previous_day = memory
        days = day - previous_day
        if days <= 0:
            factor = math.exp(0.5425 * (rating - 3 + 0.0912)) * s ** -0.0658
            s *= factor if rating == 1 else max(1, factor)
        else:
            r = (1 + (0.9 ** (-1 / 0.1542) - 1) * days / s) ** -0.1542
            if rating == 1:
                forgotten = (1.4835 * d ** -0.0614 * ((s + 1) ** 0.2629 - 1)
                             * math.exp(1.6483 * (1 - r)))
                s = min(forgotten, s / math.exp(0.5425 * 0.0912))
            else:
                multiplier = {2: 0.6014, 3: 1, 4: 1.8729}[rating]
                s *= 1 + (math.exp(1.8722) * (11 - d) * s ** -0.1666
                          * (math.exp(0.796 * (1 - r)) - 1) * multiplier)
        d -= 3.0194 * (rating - 3) * (10 - d) / 9
        d = 0.001 * (7.4133 - math.exp(0.8334 * 3)) + 0.999 * d
    return max(0.001, s), min(10, max(1, d)), day


def review_rows(source):
    fields = columns(source, "revlog")
    if not fields:
        return iter(())
    if not {"id", "cid", "ease"} <= fields:
        raise ValueError("unsupported Anki revlog schema")
    parts = [name if name in fields else "NULL" for name in ("type", "ivl", "factor")]
    return source.execute("SELECT cid,id,ease," + ",".join(parts)
                          + " FROM revlog ORDER BY cid,id")


def card_rows(source):
    fields = columns(source, "cards")
    names = ("id", "type", "queue", "due", "ivl", "left", "odid", "odue", "data")
    parts = [f'"{name}"' if name in fields else f'NULL AS "{name}"' for name in names]
    return source.execute("SELECT " + ",".join(parts) + " FROM cards ORDER BY id")


def restore_card(db, card, row, origin, memory, last, due, count):
    kind, queue = row["type"], row["queue"]
    if kind == 0 or (kind is None and memory is None):
        # A forgotten card retains its past answers, but is new again.
        return
    if kind == 1:
        state = LEARN_ONE if (row["left"] or 0) % 1000 > 1 else LEARN_TWO
    elif kind == 3:
        state = RELEARN
    else:
        state = REVIEW
    interval = max(1, row["ivl"] or 0)
    raw_due = row["odue"] if row["odid"] and row["odue"] else row["due"]
    if raw_due is not None and kind is not None:
        if state != REVIEW and (queue == 1 or raw_due >= 100_000_000):
            due = local_seconds(raw_due)
        elif origin is not None:
            due = day_start(origin + raw_due)
    data = json_dict(row["data"])
    if isinstance(data.get("lrt"), int) and data["lrt"] > 0:
        last = local_seconds(data["lrt"])
    if not last and due:
        last = due - interval * DAY
    if not due and last:
        due = day_start(study_day(last) + interval)
    # A modern export may carry the writer's optimized FSRS state. Otherwise
    # use the replay, or an interval-based estimate if the log was stripped.
    s, d = data.get("s"), data.get("d")
    if not (isinstance(s, (int, float)) and 0 < s < math.inf
            and isinstance(d, (int, float)) and 1 <= d <= 10):
        s, d = memory[:2] if memory else (interval, 5.0)
    db.execute("UPDATE card_state SET state=?,stability=?,difficulty=?,last=?,due=?,revision=? "
               "WHERE id=?", (state, s, d, last, due, count, card))


def import_history(path, db, card_ids, progress):
    """Merge two ordered cursors so even long histories need no per-card log list."""
    progress.start("Importing review history", len(card_ids))
    total = suspended = 0
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as source:
        source.execute("PRAGMA trusted_schema=OFF")
        source.row_factory = sqlite3.Row
        origin = creation_day(source)
        events = review_rows(source)
        event = next(events, None)
        for index, row in enumerate(card_rows(source), 1):
            cid = row["id"]
            if cid not in card_ids:
                continue
            card = card_ids[cid]
            memory = None
            last = due = count = 0
            suspended += row["queue"] == -1
            while event is not None and event[0] <= cid:
                owner, stamp, rating, kind, interval, factor = event
                event = next(events, None)
                if owner != cid:
                    continue
                if kind == 4 and factor == 0:  # Anki "Forget"
                    memory = None
                    last = due = 0
                if kind in (4, 5) or rating not in (1, 2, 3, 4):
                    continue
                answered = local_seconds(stamp // 1000)
                day = study_day(answered)
                first = int(memory is None and kind in (None, 0))
                if kind != 3 or factor != 0:  # Preview ratings do not reschedule.
                    memory = fsrs_memory(memory, rating, day)
                    last = answered
                    if interval and interval < 0:
                        due = local_seconds(stamp // 1000 - interval)
                    elif interval:
                        due = day_start(day + interval)
                    else:
                        due = 0
                s, d = memory[:2] if memory else (None, None)
                db.execute("INSERT INTO reviews(card,day,answered,rating,first,stability,"
                           "difficulty,due) VALUES(?,?,?,?,?,?,?,?)",
                           (card, day, answered, rating, first, s, d, due or None))
                count += 1
            restore_card(db, card, row, origin, memory, last, due, count)
            total += count
            progress.update(index)
    db.execute("INSERT INTO daily(day,total,introduced) "
               "SELECT day,count(*),sum(first) FROM reviews GROUP BY day")
    if not total:
        print("majime-import: no review history found; export the APKG with scheduling included",
              file=sys.stderr)
    if suspended:
        print(f"majime-import: {suspended} suspended cards imported as active", file=sys.stderr)
    return total
