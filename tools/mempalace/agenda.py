"""Private, transactional state shared by the daily briefing and project updates."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import secrets
import sqlite3
import unicodedata
from contextlib import closing, contextmanager

from desk import safe_child
from local_answers import LOCAL
from morning import parse_day

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY, first TEXT NOT NULL, last TEXT NOT NULL,
    kind TEXT NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL, until TEXT NOT NULL,
    origin TEXT NOT NULL, excerpt INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'open', snooze TEXT NOT NULL DEFAULT '',
    by TEXT NOT NULL DEFAULT 'you', reason TEXT NOT NULL DEFAULT '', changed TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seen (
    item TEXT NOT NULL, day TEXT NOT NULL, PRIMARY KEY (item,day));
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY, item TEXT NOT NULL, action TEXT NOT NULL,
    before TEXT NOT NULL, stamp TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS history ON actions(item,id);
CREATE TABLE IF NOT EXISTS pending (day TEXT PRIMARY KEY, document TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS progress (
    project TEXT NOT NULL, day TEXT NOT NULL, progress TEXT NOT NULL,
    next TEXT NOT NULL, outdated INTEGER NOT NULL, refs TEXT NOT NULL,
    saved TEXT NOT NULL, adopted INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(project,day));
"""
# Added to existing stores in place. An app that is still running simply never looks at them.
LATER = (
    """CREATE TABLE IF NOT EXISTS notes (
        id TEXT PRIMARY KEY, subject TEXT NOT NULL, text TEXT NOT NULL,
        day TEXT NOT NULL, refs TEXT NOT NULL, saved TEXT NOT NULL,
        state TEXT NOT NULL, next TEXT NOT NULL, item TEXT NOT NULL, changed TEXT NOT NULL)""",
    "CREATE TABLE IF NOT EXISTS marks (name TEXT PRIMARY KEY, value TEXT NOT NULL)",
)


@contextmanager
def connection(root, *, write=False):
    directory = safe_child(root, ".second-brain")
    path = safe_child(directory, "agenda.sqlite3")
    if write:
        directory.mkdir(mode=0o700, exist_ok=True)
        directory.chmod(0o700)
        try:
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600))
        except FileExistsError:
            pass
    elif not path.exists():
        yield None
        return
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("事项库应为本机独立文件。")
    for suffix in ("-journal", "-wal", "-shm"):
        safe_child(directory, path.name + suffix)
    if write:
        path.chmod(0o600)
    mode = "rw" if write else "ro"
    with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1):
            raise ValueError("事项库版本不匹配，请更新应用。")
        if not version and not write:
            yield None
            return
        with db:
            if not version:
                db.executescript("BEGIN IMMEDIATE;" + SCHEMA + "PRAGMA user_version=1;")
            else:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            for table in LATER if write else ():
                db.execute(table)
            yield db


def short(value, name, limit, *, optional=False):
    if isinstance(value, str) and "\x00" not in value and (not value or value.splitlines() == [value]):
        text = value.strip()
        width = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
        if (text or optional) and width <= limit * 2:
            return text
    raise ValueError(f"请将 {name} 写成一行，最多 {limit} 个全角字，两个半角字符算一字。")


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"x?[0-9a-f]{12}", value):
        raise ValueError("事项编号无效，请使用 read 返回的 id。")
    return value


def shift(day, count):
    return (parse_day(day) + dt.timedelta(days=count)).isoformat()


def days(item, day):
    """How long it has been waiting. Something finished and raised again starts over."""
    seen = set(item.get("seen", ()))
    start = (item.get("reopened") or "")[:10]
    count = 0
    while day in seen and day >= start:
        count += 1
        day = shift(day, -1)
    return max(1, count)


def struck_out(db):
    """Reminders of a line the reader called wrong. Taking that back restores them as they were."""
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE name='notes'").fetchone():
        return set()
    return {r[0] for r in db.execute("SELECT item FROM notes WHERE state='wrong' AND item!=''")}


def records(db):
    if db is None:
        return {}
    rows, hidden = {}, struck_out(db)
    marked = db.execute("SELECT 1 FROM sqlite_master WHERE name='marks'").fetchone()
    stale = {r[0][6:] for r in db.execute("SELECT name FROM marks WHERE name LIKE 'stale %'")} if marked else set()
    for row in db.execute("""
        SELECT i.*, (SELECT group_concat(day) FROM seen WHERE item=i.id) dates,
          (SELECT max(id) FROM actions WHERE item=i.id AND undone=0 AND action!='undo') action,
          (SELECT max(stamp) FROM actions WHERE item=i.id AND undone=0 AND action='reopen') reopened
        FROM items i
    """):
        if row["id"] in hidden:
            continue
        item = dict(row)
        item["seen"] = (item.pop("dates") or "").split(",")
        item["origin"] = json.loads(item["origin"])
        item["stale"] = item["id"] in stale
        rows[item["id"]] = item
    return rows


def remember(db, entry, day, origins, *, previous=None):
    """Record a mention without modifying the human decision or its timestamp."""
    uid = entry.get("id")
    if uid == "new":
        uid = secrets.token_hex(6)
    identifier(uid)
    combined = (previous or {}).get("origin", []) + origins
    places = {}
    for place in reversed(combined):
        places.setdefault((place["day"], place["key"], place.get("id")), place)
    origin = list(places.values())[7::-1]
    if not origin:
        raise ValueError("事项缺少来源，请补充 refs。")
    db.execute(
        """INSERT INTO items(id,first,last,kind,title,detail,until,origin,excerpt,changed)
           VALUES(?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET last=max(last,excluded.last),
             kind=excluded.kind, title=excluded.title, detail=excluded.detail,
             until=excluded.until, origin=excluded.origin, excerpt=excluded.excerpt""",
        (
            uid, entry.get("first") or day, day, entry["kind"], entry["title"],
            entry.get("detail", ""), entry.get("until", ""), json.dumps(origin),
            int(entry.get("excerpt", False)), day,
        ),
    )
    db.execute("INSERT OR IGNORE INTO seen VALUES(?,?)", (uid, day))
    return uid, origin


def plan(db, uid, entry, origin):
    """Something to bring up on a later day. Until then nothing lists it."""
    db.execute(
        """INSERT INTO items(id,first,last,kind,title,detail,until,origin,excerpt,changed)
           VALUES(?,?,?,?,?,?,?,?,0,?)""",
        (
            uid, entry["on"], entry["on"], entry["kind"], entry["title"], entry["detail"],
            entry["until"], json.dumps(origin, ensure_ascii=False), entry["on"],
        ),
    )
    db.execute("INSERT INTO seen VALUES(?,?)", (uid, entry["on"]))


def put_off(row, day):
    """The reader chose "tomorrow". A date set by a line of memory is not his choice."""
    chosen = len(row["changed"]) > 10 and shift(row["changed"][:10], 1) == row["snooze"]
    return row["state"] == "open" and row["snooze"] > day and chosen


def expected(row, day):
    """The later day a planned item will come up on, if it is still to come."""
    if row["state"] != "open" or put_off(row, day):
        return ""
    return max((d for d in (row["first"], row["snooze"]) if d > day), default="")


def read_until(db, name):
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE name='marks'").fetchone():
        return None
    row = db.execute("SELECT value FROM marks WHERE name=?", (name,)).fetchone()
    return dt.datetime.fromisoformat(row[0]) if row else None


def mark_stale(db, uid, day, stale):
    """A report this item rests on was changed, and nobody has confirmed the item since."""
    if stale:
        db.execute("INSERT OR REPLACE INTO marks VALUES(?,?)", ("stale " + uid, day))
    else:
        db.execute("DELETE FROM marks WHERE name=?", ("stale " + uid,))


def mark_read(db, name, until):
    """Never backwards. A slower run that started earlier has not read less than this one."""
    last = read_until(db, name)
    until = max(until, last) if last else until
    db.execute("INSERT OR REPLACE INTO marks VALUES(?,?)", (name, until.isoformat(timespec="seconds")))


def replan(db, row, entry, origin, day):
    """New words, maybe a new date, for something already planned. It stays one item throughout, so
    nothing done to it earlier can bring back the old date next to the new one."""
    uid, on = row["id"], max(entry["on"], day)
    db.execute(
        "UPDATE items SET title=?, detail=?, until=?, origin=? WHERE id=?",
        (entry["title"], entry["detail"], entry["until"], json.dumps(origin, ensure_ascii=False), uid),
    )
    mark_stale(db, uid, day, False)
    if row["first"] > day:
        # Nobody has seen it yet. It simply starts on another day.
        db.execute("UPDATE items SET first=?, last=?, changed=? WHERE id=?", (on, on, on, uid))
        db.execute("DELETE FROM seen WHERE item=?", (uid,))
    elif put_off(row, day) and on <= row["snooze"]:
        return
    elif row["state"] == "open" and on == day and row["snooze"] <= day and row["last"] >= shift(day, -7):
        return
    else:
        db.execute(
            "UPDATE items SET state='open', by='you', reason='', snooze=?, last=max(last,?), changed=? WHERE id=?",
            (on if on > day else "", day, day, uid),
        )
        db.execute("UPDATE actions SET undone=1 WHERE item=?", (uid,))
        # A later day it was once planned for no longer counts.
        db.execute("DELETE FROM seen WHERE item=? AND day>?", (uid, day))
    db.execute("INSERT OR IGNORE INTO seen VALUES(?,?)", (uid, on))


def change(db, uid, action, day, now, *, reason="", expect=None):
    row = db.execute("SELECT * FROM items WHERE id=?", (uid,)).fetchone()
    if row is None:
        raise ValueError("找不到这条事项，请刷新后重试。")
    before = {key: row[key] for key in ("state", "snooze", "by", "reason", "changed")}
    stamp = day + " " + now.astimezone(LOCAL).strftime("%H:%M:%S")
    if action == "undo":
        last = db.execute(
            "SELECT id,before FROM actions WHERE item=? AND undone=0 AND action!='undo' "
            "ORDER BY id DESC LIMIT 1", (uid,)
        ).fetchone()
        if last is None:
            raise ValueError("这条事项没有可撤销的操作。")
        # Undo only what the reader saw. Another window may have decided something since.
        if expect is not None and last["id"] != expect:
            raise ValueError("这条刚在别处改过，没有撤销。")
        after = json.loads(last["before"])
        db.execute("UPDATE actions SET undone=1 WHERE id=?", (last["id"],))
    else:
        state = {"done": "done", "mute": "muted", "later": "open", "reopen": "open"}[action]
        snooze = shift(day, 1) if action == "later" else ""
        # Duplicate clicks in two windows should only take one undo.
        if row["state"] == state and row["snooze"] == snooze:
            return
        if row["state"] == "muted" or (row["state"] == "done" and action != "reopen"):
            raise ValueError("请先撤销上一次操作。")
        after = dict(state=state, snooze=snooze, by="report" if reason else "you",
                     reason=reason, changed=stamp)
    db.execute(
        "INSERT INTO actions(item,action,before,stamp) VALUES(?,?,?,?)",
        (uid, action, json.dumps(before), stamp),
    )
    db.execute(
        "UPDATE items SET state=:state,snooze=:snooze,by=:by,reason=:reason,changed=:changed "
        "WHERE id=:id", {**after, "id": uid},
    )


def mark(root, item_id, action, *, day, now, fallback=None, expect=None):
    identifier(item_id)
    parse_day(day)
    if action not in ("done", "later", "mute", "undo"):
        raise ValueError("请选择完成、推迟、不再提醒或撤销。")
    with connection(root, write=True) as db:
        if not db.execute("SELECT 1 FROM items WHERE id=?", (item_id,)).fetchone():
            if not fallback or fallback.get("id", item_id) != item_id:
                raise ValueError("找不到这条事项，请刷新后重试。")
            origins = fallback.get("from") or [
                {"day": day, "key": k} for k in fallback.get("sources", [])
            ]
            remember(db, {**fallback, "id": item_id}, fallback.get("first", day), origins)
        change(db, item_id, action, day, now, expect=expect)
