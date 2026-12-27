"""What stays true between conversations. One line each, with the words it rests on.

A line is never edited in place. A newer one takes over and the old one keeps its evidence, so
it stays visible what used to be believed and when that changed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import re
import secrets
import sys

import agenda
import briefing
import catalog
import local_answers as local
import progress
from desk import plain
from morning import SOURCES, Morning, parse_day
from workspace import Reach

LIMIT = 60  # Every line is read by every new session and by the daily run. Merge before adding.
WEEK = dt.timedelta(days=7)


def records(db):
    """An older app may have created the store before this table existed."""
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE name='notes'").fetchone():
        return {}
    rows = {}
    for row in db.execute("SELECT * FROM notes ORDER BY day DESC, saved DESC, rowid"):
        rows[row["id"]] = {**dict(row), "refs": json.loads(row["refs"])}
    return rows


def _shown(row, rows):
    result = {k: row[k] for k in ("id", "subject", "text", "day", "changed")}
    result["from"] = [{k: v for k, v in ref.items() if k != "quote"} for ref in row["refs"]]
    # What it took over from. Without this, an older answer elsewhere looks equally valid.
    old = [r for r in rows.values() if r["next"] == row["id"]]
    if old:
        result["before"] = [{"text": r["text"], "day": r["day"]} for r in old]
    return result


def spoken(places):
    """Backed by conversations the user had, and nothing else. Group chats and mail are written by
    other people, so a line that draws on them is looked up when needed, never handed out ahead."""
    return bool(places) and all(place["key"] == "chat" for place in places)


def current(root):
    with agenda.connection(root) as db:
        rows = records(db)
    return [_shown(r, rows) for r in rows.values() if r["state"] == "current"]


def grouped(rows):
    """Newest subject first, and newest line first within it."""
    result = {}
    for row in rows:
        result.setdefault(row["subject"], []).append(row)
    return result


def coming(root, day, *, days=14):
    """Reminders that have not come up yet. Their day has already been chosen."""
    with agenda.connection(root) as db:
        rows = agenda.records(db).values()
        last = agenda.shift(day, days)
        return sorted(
            (
                {"on": on, "title": r["title"], **({"until": r["until"]} if r["until"] else {}),
                 "from": r["origin"]}
                for r in rows if (on := agenda.expected(r, day)) and on <= last
            ),
            key=lambda r: r["on"],
        )


def _reminder_state(item, day):
    if item["state"] != "open":
        return {"title": item["title"], "state": "用户处理过了" if item["by"] == "you" else "已经结束"}
    if agenda.put_off(item, day):
        return {"title": item["title"], "state": f"用户推迟到 {item['snooze']}"}
    return {"title": item["title"], "on": agenda.expected(item, day) or item["first"]}


def read(root, library, home, now):
    now = now.astimezone(local.LOCAL)
    day = now.date().isoformat()
    with agenda.connection(root) as db:
        rows, last = records(db), agenda.read_until(db, "notes")
        items = agenda.records(db)
    # A few days without a run are caught up. The first run starts from the last two.
    start = max(now - WEEK, last) if last else now - dt.timedelta(hours=48)
    projects = progress._projects(root, library, home)
    catalogue, failed = local._catalogue(home)
    conversations = []
    for info, ref in catalogue.values():
        answers = progress._recent(home, info, ref, start, now, failed=failed)
        if not answers:
            continue
        entry = {k: local.shared(info)[k] for k in ("id", "title", "via")}
        for page, folders in projects.values():
            if progress._matches(info, folders):
                # The previous step has just shown these at length.
                entry["project"] = page["title"]
                for answer in answers:
                    answer["body"] = progress._opening(answer["body"])
        conversations.append({**entry, "time": answers[0]["time"], "answers": answers})
    conversations.sort(key=lambda row: row["time"], reverse=True)
    for row in [r for r in conversations if "project" not in r][6:]:
        for answer in row["answers"]:
            answer["body"] = progress._opening(answer["body"])
    kept = []
    for row in rows.values():
        if row["state"] == "current":
            entry = {k: row[k] for k in ("id", "subject", "text", "day")}
            entry["quotes"] = [ref["quote"] for ref in row["refs"]]
            if row["item"] in items:
                entry["remind"] = _reminder_state(items[row["item"]], day)
            kept.append(entry)
    return progress._unfinished({
        "day": day, "until": now.isoformat(timespec="seconds"),
        "limit": LIMIT, "notes": kept,
        "wrong": [{k: r[k] for k in ("subject", "text")} for r in rows.values() if r["state"] == "wrong"][:30],
        "conversations": conversations,
    }, failed, start)


def _unsafe(text):
    """These lines are loaded into every session and kept for good, and so are the quotes behind
    them. Nothing in either should work as an address, a key or someone's number."""
    if briefing.hide_codes(text) != text:
        return "口令"
    if re.search(r"://|www\.|[\w.+-]+@[\w-]+\.|`|wxid_", text, re.IGNORECASE):
        return "链接、邮箱、微信号或命令"
    if re.search(r"\d(?:[ -]?\d){7,}", re.sub(r"\d{4}-\d\d-\d\d(?: \d\d:\d\d)?", "", text)):
        return "证件号、电话或账号"
    return ""


def _words(value, name, limit, *, optional=False):
    text = agenda.short(value, name, limit, optional=optional).rstrip("。")
    if found := _unsafe(text):
        raise ValueError(f"{name} 里不要写{found}。")
    return text


def _evidence(refs, home, feed, catalogue, now):
    """Each quote has to be found where it is said to be. The day comes from there as well."""
    if not isinstance(refs, dict) or not refs:
        raise ValueError("每条都要有 refs，写明依据的原话。")
    checked = []
    for key, quote in refs.items():
        quote = briefing.line(quote, 80, "引文")
        if len(plain(quote)) < 4:
            raise ValueError("refs 至少引用 4 个连续字符。")
        if found := _unsafe(quote):
            raise ValueError(f"引文会一直留着，请换一段不带{found}的原话。")
        if key in catalogue:
            info, ref = catalogue[key]
            said = progress._recent(home, info, ref, now - dt.timedelta(days=400), now, quote=quote)
            if not said:
                raise ValueError(f"在对话 {key} 的最终答复里没找到这句原话，请照抄。")
            checked.append({
                "day": said[0]["time"][:10], "key": "chat", "id": key,
                "title": local.shared(info)["title"], "quote": quote,
            })
            continue
        day, _, source = str(key).rpartition(" ")
        if source not in SOURCES:
            raise ValueError(f"refs 的 {key} 不是对话编号，也不是来源名。")
        issue = feed.edition(day) if day else feed.edition(now=now)
        body = next((r.get("body") or "" for r in issue["rows"] if r["key"] == source), "")
        if plain(quote) not in plain(briefing.for_summary(body)):
            raise ValueError(f"在 {issue['day']} 的{SOURCES[source][0]}里没找到这句原话，请照抄。")
        checked.append({"day": issue["day"], "key": source, "quote": quote})
    return checked


def _reminder(value, day, now):
    if not isinstance(value, dict):
        raise ValueError("remind 应为对象，含 on 和 title。")
    on = value.get("on")
    if not isinstance(on, str):
        raise ValueError("remind.on 写开始提醒的日子，YYYY-MM-DD。")
    parse_day(on)
    if on < day:
        raise ValueError("remind.on 已经过去，要提醒就写今天或以后。")
    content = briefing._content({
        "kind": "do", "title": value.get("title"),
        "detail": value.get("detail", ""), "until": value.get("until", ""),
    })
    if content["until"] and content["until"] < max(on, now.strftime("%Y-%m-%d %H:%M")):
        raise ValueError("remind.until 早于开始提醒的时间，请核对。")
    _words(content["title"], "remind.title", 24)
    _words(content["detail"], "remind.detail", 50, optional=True)
    return {**content, "on": on}


def _numbers(text):
    return re.findall(r"[0-9]+", text)


def _alike(one, other):
    one, other = briefing._normalize(one), briefing._normalize(other)
    return one == other or difflib.SequenceMatcher(None, one, other).ratio() >= 0.82


def _check_repeat(entry, rows):
    subject = briefing._normalize(entry["subject"])
    for row in rows.values():
        if not _alike(row["text"], entry["text"]):
            continue
        if row["state"] == "wrong" and _numbers(row["text"]) == _numbers(entry["text"]):
            raise ValueError(f"用户说过这条不对，不要再记：{row['text']}")
        same = row["state"] == "current" and briefing._normalize(row["subject"]) == subject
        if same and row["id"] not in entry["replaces"] and not entry["distinct"]:
            raise ValueError(
                f"和 {row['id']}「{row['text']}」差不多。说法变了就在 replaces 里写它，没变就不用再记，"
                '确实是两件事可加 "distinct": true。'
            )


def _check_reminder(entry, items, day):
    """The page may already carry it, or the reader may have ticked it off this month."""
    title, recent = entry["remind"]["title"], agenda.shift(day, -30)
    for row in items.values():
        if entry["distinct"] or (row["state"] != "open" and row["changed"][:10] < recent):
            continue
        if _alike(row["title"], title) and _numbers(row["title"]) == _numbers(title):
            state = "已经在提醒" if row["state"] == "open" else "用户已经处理过"
            raise ValueError(
                f"「{title}」{state}（{row['title']}），请去掉 remind。确实是另一件事可加 \"distinct\": true。"
            )


def _remind(db, items, linked, entry, day, now):
    """The reminder this line goes on with. A new wording takes over the old one's reminder along
    with whatever the reader did about it, unless the entry says otherwise."""
    old = [items[uid] for uid in linked if uid in items]
    waiting = [row for row in old if row["state"] == "open"]
    remind = entry["remind"]
    origin = [{k: v for k, v in ref.items() if k != "quote"} for ref in entry["refs"]]
    if not remind and not entry["quiet"]:
        if len(waiting) > 1:
            names = "、".join(f"「{row['title']}」" for row in waiting)
            raise ValueError(f"合并的几条各有提醒：{names}。请写明合并后的 remind，或者分开写。")
        return (waiting or old or [{"id": ""}])[0]["id"]
    for row in waiting if entry["quiet"] else waiting[1:]:
        agenda.change(db, row["id"], "done", day, now, reason=entry["text"])
    if entry["quiet"]:
        return ""
    if waiting or (old and entry["moved"]):
        # Always the same item. A second one could be brought back next to the first.
        agenda.replan(db, (waiting or old)[0], remind, origin, day)
    if old:
        return (waiting or old)[0]["id"]
    _check_reminder(entry, {k: v for k, v in items.items() if k not in linked}, day)
    uid = secrets.token_hex(6)
    agenda.plan(db, uid, remind, origin)
    return uid


def save(root, library, home, payload, now):
    now = now.astimezone(local.LOCAL)
    day = now.date().isoformat()
    if not isinstance(payload, dict) or payload.get("day") != day:
        raise ValueError("请按北京时间填写今天的 day。")
    until = progress.reading_time(payload, now, "notes read")
    adding, dropping = payload.get("add"), payload.get("drop")
    if not isinstance(adding, list) or not isinstance(dropping, list):
        raise ValueError("请提供 add 和 drop 数组，没有就给空数组。")
    feed = Morning(library, home)
    catalogue = local._catalogue(home)[0] if adding else {}
    prepared = []
    for entry in adding:
        if not isinstance(entry, dict):
            raise ValueError("add 的每一条都应为对象。")
        old = entry.get("replaces", [])
        old = [old] if isinstance(old, str) else old
        if not isinstance(old, list):
            raise ValueError("replaces 写旧的 id，几条合成一条时写数组。")
        quiet = "remind" in entry and entry["remind"] is None
        prepared.append({
            "subject": _words(entry.get("subject"), "subject", 12),
            "text": _words(entry.get("text"), "text", 60),
            "refs": _evidence(entry.get("refs"), home, feed, catalogue, now),
            "replaces": [agenda.identifier(uid) for uid in old],
            "remind": _reminder(entry["remind"], day, now) if "remind" in entry and not quiet else None,
            "quiet": quiet, "distinct": entry.get("distinct") is True, "moved": entry.get("moved") is True,
        })
    stamp = now.isoformat()
    with agenda.connection(root, write=True) as db:
        rows = records(db)
        names = {briefing._normalize(r["subject"]): r["subject"] for r in rows.values()}
        gone = set()

        def close(uid, state, following=""):
            """Whatever reminder it had goes to the line that follows, or stands on its own."""
            if uid not in rows or rows[uid]["state"] != "current" or uid in gone:
                raise ValueError(f"现在没有记着 {uid}，请用 notes read 返回的 id，每条只处理一次。")
            gone.add(uid)
            db.execute(
                "UPDATE notes SET state=?, next=?, item='', changed=? WHERE id=?",
                (state, following, stamp, uid),
            )
            return rows[uid]["item"]

        for entry in dropping:
            if not isinstance(entry, dict):
                raise ValueError("drop 的每一条都应为对象。")
            why = _words(entry.get("why"), "why", 30)
            item = agenda.records(db).get(close(agenda.identifier(entry.get("id")), "closed"))
            if item and item["state"] == "open":
                agenda.change(db, item["id"], "done", day, now, reason=why)
        for entry in prepared:
            _check_repeat(entry, {k: r for k, r in rows.items() if k not in gone})
            uid = secrets.token_hex(6)
            items = agenda.records(db)
            linked = [item for old in entry["replaces"] if (item := close(old, "replaced", uid))]
            subject = names.setdefault(briefing._normalize(entry["subject"]), entry["subject"])
            row = {
                "id": uid, "subject": subject, "text": entry["text"],
                "day": max(ref["day"] for ref in entry["refs"]), "refs": entry["refs"],
                "saved": stamp, "state": "current", "next": "",
                "item": _remind(db, items, linked, entry, day, now), "changed": stamp,
            }
            db.execute(
                "INSERT INTO notes VALUES(:id,:subject,:text,:day,:refs,:saved,:state,:next,:item,:changed)",
                {**row, "refs": json.dumps(row["refs"], ensure_ascii=False)},
            )
            rows[uid] = row
        kept = sum(r["state"] == "current" for k, r in rows.items() if k not in gone)
        if prepared and kept > LIMIT:
            raise ValueError(f"最多记 {LIMIT} 条，现在会有 {kept} 条。请先合并或收起用不上的。")
        agenda.mark_read(db, "notes", until)
    changed = sum(bool(entry["replaces"]) for entry in prepared)
    return {"added": len(prepared) - changed, "changed": changed, "closed": len(dropping), "kept": kept}


def correct(root, uid, action, now, *, expect=""):
    """The reader has the last word. A line marked wrong stops being told to anyone, and its
    reminder disappears with it. Undo takes back only the mark this window made."""
    agenda.identifier(uid)
    before, after = {"wrong": ("current", "wrong"), "undo": ("wrong", "current")}.get(action, (None, None))
    if not after:
        raise ValueError("请选择不对或撤销。")
    stamp = now.astimezone(local.LOCAL).isoformat()
    with agenda.connection(root, write=True) as db:
        row = records(db).get(uid)
        if not row or row["state"] != before or (action == "undo" and row["changed"] != expect):
            raise ValueError("这条刚更新过，请刷新后再看。")
        db.execute("UPDATE notes SET state=?, changed=? WHERE id=?", (after, stamp, uid))
    return stamp


def match(rows, query, limit=6):
    """There are few enough to compare one by one, so a whole question works as well as a word.
    Lines with only some of the words say which are missing, like everywhere else."""
    words = local.wanted(query)
    grams = {t for t in catalog.tokens(query) if t not in catalog.STOP}
    quoted = len(words) == 1 and words[0] != " ".join(query.split()).casefold()
    hits, near = [], []
    for row in rows:
        text = f"{row['subject']} {row['text']}".casefold()
        missing = [w for w in words if w not in text]
        shared = sum(g in catalog.normalize(text) for g in grams)
        if len(missing) < len(words):
            hits.append({**row, "missing": missing})
        elif shared >= 2 and not quoted:
            near.append((shared, {**row, "loose": True}))
    hits.sort(key=lambda row: row["day"], reverse=True)
    near.sort(key=lambda pair: (pair[0], pair[1]["day"]), reverse=True)
    return (local.best(hits, words) or [row for _, row in near])[:limit]


def command(root, library, args):
    parser = argparse.ArgumentParser(prog="./brain notes", description="几家 AI 共用的、记着的事")
    parser.add_argument("action", choices=["read", "save", "status"])
    opt = parser.parse_args(args)
    now, home = dt.datetime.now(local.LOCAL), Reach(root)
    if opt.action == "save":
        done = save(root, library, home, json.load(sys.stdin), now)
        print(
            f"{now.date()} 新记 {done['added']} 条，改写 {done['changed']} 条，收起 {done['closed']} 条，"
            f"现在记着 {done['kept']} 条。"
        )
        return 0
    if opt.action == "read":
        data = read(root, library, home, now)
    else:
        data = {
            "day": now.date().isoformat(), "notes": grouped(current(root)),
            "coming": coming(root, now.date().isoformat(), days=60),
        }
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0
