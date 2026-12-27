"""Private front-page digest. Only already published editions are inputs."""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

import agenda
from desk import install_file, plain, safe_child
from local_answers import LOCAL, hide_codes
from morning import Morning, parse_day

KINDS = ("do", "check", "optional", "watch")
GAPS = ("missing", "error", "warning", "stale")


def _condition(row):
    if row.get("state") in ("warning", "stale") or row.get("since"):
        return [row.get("state"), row.get("since", ""), row.get("message", "")]
    return None


def revisions(issue):
    """Keep legacy hashes for healthy sources. Only flag entries citing a changed source."""
    result = {}
    for row in issue["rows"]:
        if row.get("body"):
            digest = hashlib.sha256(row["body"].encode())
            condition = _condition(row)
            if condition:
                digest.update(json.dumps(condition).encode())
            result[row["key"]] = digest.hexdigest()
    return result


def edition_id(issue):
    # A warning also matters when there is no body to cite.
    conditions = {
        r["key"]: _condition(r) for r in issue["rows"] if not r.get("body") and _condition(r)
    }
    data = json.dumps([issue["day"], revisions(issue), conditions], sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()[:20]


def location(root, day):
    parse_day(day)
    return safe_child(root, ".second-brain", "briefings", day + ".json")


def line(value, limit, name="要点"):
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= limit
        or value.splitlines() != [value] or "\x00" in value
    ):
        raise ValueError(f"{name}应为一行，最多 {limit} 个字符。")
    return value.strip()


def for_summary(body):
    """Remove navigation, common identifiers and codes before automatic synthesis."""
    text = re.sub(r"\[([^\]\n]+)\]\([^)\n]+\)", r"\1", body)
    text = re.sub(r"<?https?://[^\s<>]+>?|wxid_[\w-]+|\d+@chatroom|[\w.+-]+@[\w.-]+", "", text)
    text = hide_codes(text)
    return re.sub(
        r"(?m)^\s*(?:—+|出处[：:])\s*(.+?)\s*·\s*\d\d?-\d\d?\s+\d\d?:\d\d.*$",
        r"— \1",
        text,
    )


def early_entries(row):
    """Keep explicit requests visible before synthesis. Never infer obligations from headlines."""
    source = row["key"]
    if not row.get("body") or source not in ("canvas", "mail", "groups"):
        return
    body = for_summary(row["body"])
    # A failed check asks for nothing by itself. One that missed some courses may still have
    # found a deadline.
    if row["state"] == "warning" and not (source == "canvas" and re.search(r"[1-9]\d*\s*项", body)):
        return
    if source == "canvas":
        if re.search(r"暂无|没有|未发现|无待交|无到期|未找到", body[:170]) and not re.search(
            r"[1-9]\d*\s*项|状态待确认|覆盖不全|无法核对", body
        ):
            yield "watch", "课程日历检查结果", body
        else:
            yield "check", "核对课程提醒", body
        return
    sections = re.split(r"(?m)(?=^(?:#{1,4}[ \t]|\*\*[^*\n]{1,32}\*\*[ \t]*$))", body)
    for section in sections:
        heading, _, text = section.partition("\n")
        if not re.search(
            r"要[我你]?处理|需要优先|优先(?:处理|核对|回复)|尽快(?:处理|核对|回复)|需要回复|急需处理",
            heading,
        ):
            continue
        for found in re.finditer(
            r"(?m)^(?:[-*]|\d+[.、)）])[ \t]+(.+)((?:\n[ \t]+(?![ \t—-]).+)*)", text
        ):
            value = found[1] + found[2]
            if re.search(
                r"暂无|无须|无需|没有需要|未发现|已处理|和你无关|不用回复|不需要回复|只有上面",
                value,
            ):
                continue
            label = re.match(r"\*\*(.+?)\*\*", value)
            title = label[1] if label else ""
            detail = value[label.end() :].lstrip(" ：:·") if label else value
            kind = (
                "optional"
                if re.search("可选|如果想|感兴趣|要参加的话|如有需要|邀请码|自愿", value)
                else "check"
            )
            yield kind, title if title and detail else row["label"], detail or title


def _temporary(day, entry):
    fields = [day, entry["sources"], entry["title"], entry["detail"]]
    return "x" + hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:12]


def _content(data, *, legacy=False):
    if not isinstance(data, dict) or data.get("kind") not in KINDS:
        raise ValueError("请选择要点类型 do、check、optional 或 watch。")
    until = data.get("until", "")
    if until != "":
        try:
            if not isinstance(until, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", until):
                raise ValueError
            dt.datetime.strptime(until, "%Y-%m-%d %H:%M")
        except ValueError:
            raise ValueError("明确的截止时间应为北京时间 YYYY-MM-DD HH:MM。") from None
    title, detail = data.get("title"), data.get("detail")
    return {
        "kind": data["kind"],
        "title": line(title, 48) if legacy else agenda.short(title, "title", 24),
        "detail": line(detail, 150) if legacy else agenda.short(detail, "detail", 50, optional=True),
        "until": until,
    }


def _origins(day, keys):
    return [{"day": day, "key": key} for key in keys]


def _sources(origin):
    return list(dict.fromkeys(r["key"] for r in origin))


def _load(root, day, db):
    path = location(root, day)
    pending = db.execute("SELECT document FROM pending WHERE day=?", (day,)).fetchone() if db else None
    if not pending and (not path.is_file() or path.stat().st_size > 2 * 1024 * 1024):
        return None
    data = json.loads(pending[0] if pending else path.read_bytes())
    if data["day"] != day or not isinstance(data["revisions"], dict) or not isinstance(data["items"], list):
        raise ValueError("要点文件格式有误。")
    dt.datetime.strptime(data["written"], "%Y-%m-%d %H:%M")
    legacy = "format" not in data
    if (legacy and not 1 <= len(data["items"]) <= 10) or (not legacy and data["format"] != 2):
        raise ValueError("要点文件版本有误。")
    for entry in data["items"]:
        keys = entry["sources"]
        if not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys):
            raise ValueError("每条要点都需要出处。")
        if legacy:
            entry.update(_content(entry, legacy=True))
            entry["id"] = _temporary(day, entry)
            entry["from"] = _origins(day, keys)
        else:
            agenda.identifier(entry["id"])
            if entry["kind"] not in KINDS or not all(
                isinstance(entry[k], str) for k in ("title", "detail", "until")
            ):
                raise ValueError("要点内容有误。")
            entry.setdefault("from", _origins(day, keys))
            for source in entry["from"]:
                parse_day(source["day"])
                if source["key"] not in keys:
                    raise ValueError("要点来源有误。")
    # A reminder whose line was called wrong may have been copied into the day's file by then.
    hidden = agenda.struck_out(db)
    data["items"] = [entry for entry in data["items"] if entry["id"] not in hidden]
    return data


def load(root, day):
    try:
        with agenda.connection(root) as db:
            return _load(root, day, db)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _context(root, day, db, *, writing=False):
    """Also make unmarked legacy entries available to the first editor after the upgrade."""
    items = agenda.records(db)
    doc = None
    for offset in range(8):
        date = agenda.shift(day, -offset)
        try:
            previous = _load(root, date, db)
        except (OSError, KeyError, TypeError, ValueError):
            if writing and not offset:
                raise ValueError("当天要点文件无法核对，请检查原文件。") from None
            continue
        if not offset:
            doc = previous
        # Entries from before this version never recorded whether they were handled.
        # Show them on their own day, but do not present them as unfinished business.
        if not previous or (offset and "format" not in previous):
            continue
        for entry in previous["items"]:
            uid = entry["id"]
            if uid in items:
                continue
            items[uid] = {
                **entry, "origin": entry["from"], "state": "open", "snooze": "", "by": "you",
                "first": date, "last": date, "changed": date, "reason": "", "seen": [date],
                # An editor may still pick one up by its id. Until then it is not a commitment.
                "unsaved": True,
            }
            if writing and "format" in previous:
                agenda.remember(db, entry, date, entry["from"])
                items[uid]["unsaved"] = False
    return doc, items


def _lapsed(row, day):
    """Unmentioned for a week. Something with a deadline still ahead waits for it instead."""
    return max(row["last"], row["snooze"]) < agenda.shift(day, -7) and row["until"][:10] < day


def _visible(records, day, *, include_later=False):
    recent = agenda.shift(day, -30)
    for row in records.values():
        if row["first"] > day:
            continue
        if row["state"] == "open":
            # "Tomorrow" is a promise. The week starts again on the day it comes back.
            if row["last"] > day or _lapsed(row, day):
                continue
            if not include_later and row["snooze"] > day:
                continue
        elif row["state"] == "done" and row["changed"][:10] < recent:
            continue
        yield row


def read(root, issue):
    day = issue["day"]
    reports = []
    for r in issue["rows"]:
        row = {
            k: v for k, v in r.items()
            if k in ("key", "label", "state", "period", "message", "stamp", "since")
        }
        if r.get("body"):
            row["body"] = for_summary(r["body"])
        reports.append(row)
    with agenda.connection(root) as db:
        _, records = _context(root, day, db)
    opened, closed = [], []
    for row in _visible(records, day):
        # Whoever sorts the reports may not be meant to read conversations. What only came from
        # one is looked after by `notes`. A repeat is still caught when it is saved.
        if all(place["key"] == "chat" for place in row["origin"]):
            continue
        if row["state"] == "open":
            opened.append({
                **{k: row[k] for k in ("id", "kind", "title", "detail", "until", "first")},
                "days": agenda.days(row, day), "sources": _sources(row["origin"]),
            })
        else:
            closed.append({
                **{k: row[k] for k in ("id", "title", "state")}, "on": row["changed"][:10],
            })
    return {"day": day, "edition": edition_id(issue), "reports": reports,
            "open": opened, "closed": closed}


def _normalize(title):
    return "".join(c for c in unicodedata.normalize("NFKC", title).casefold() if c.isalnum())


def _repeats(record, detail, day):
    """The same line again. Something already handled hides only identical text on a later day,
    so the next assignment from the same course is never mistaken for the last one."""
    old, new = _normalize(record["detail"]), _normalize(detail)
    if old == new:
        return True
    if not old or not new or (record["state"] != "open" and record["last"] != day):
        return False
    numbers = [re.findall(r"[0-9一二三四五六七八九十]+", v) for v in (old, new)]
    return numbers[0] == numbers[1] and (old in new or new in old)


def _check_new(entry, candidates):
    if entry.get("distinct") is True:
        return
    title = _normalize(entry["title"])
    for other in candidates:
        name = _normalize(other["title"])
        if title == name or difflib.SequenceMatcher(None, title, name).ratio() >= 0.82:
            raise ValueError(
                f"「{entry['title']}」与 {other['id']}「{other['title']}」相似，请改用该 id。"
                '确实不同的事项可加 "distinct": true。'
            )


def _validate(issue, payload):
    day = issue["day"]
    if not isinstance(payload, dict) or payload.get("day") != day or payload.get("edition") != edition_id(issue):
        raise ValueError("汇总日期或来源有变化，请重新读取当期再整理。")
    entries, settled = payload.get("items"), payload.get("settled", [])
    evidence = {r["key"]: plain(r["body"]) for r in issue["rows"] if r.get("body")}
    if not evidence or not isinstance(entries, list) or not isinstance(settled, list):
        raise ValueError("请提供 items 和 settled 数组，并确保当期至少有一个可读来源。")
    if len(entries) > 6:
        raise ValueError("items 最多 6 条，其中 do、check、optional 合计最多 5 条。")
    seen = set()
    validated = []
    for group, is_settled in ((entries, False), (settled, True)):
        for entry in group:
            if not isinstance(entry, dict) or (is_settled and not entry.get("id")):
                raise ValueError("settled 的每一条都要填写 read 返回的 id。")
            entry = {**entry, "id": entry.get("id") or "new"}  # Older prompts never asked for one.
            uid = entry["id"]
            if uid != "new" or is_settled:
                agenda.identifier(uid)
                if uid in seen:
                    raise ValueError(f"请合并重复的事项编号 {uid}。")
                seen.add(uid)
            refs = entry.get("refs", {})
            if not isinstance(refs, dict) or not refs.keys() <= evidence.keys():
                raise ValueError("refs 仅可引用当期可读的总结。")
            if not refs and (uid == "new" or is_settled):
                raise ValueError("新事项和 settled 都必须提供当期引文 refs。")
            for key, quote in refs.items():
                excerpt = plain(line(quote, 80, "引文"))
                if len(excerpt) < 4 or excerpt not in evidence[key]:
                    raise ValueError(f"请核对 {key} 原句，至少引用 4 个连续字符。")
            content = {} if is_settled else _content(entry)
            validated.append(({**entry, **content, "refs": refs}, is_settled))
    if sum(entry["kind"] != "watch" for entry in entries) > 5:
        raise ValueError("do、check、optional 合计最多 5 条，请精简 items。")
    return validated


def _publish(root, day):
    # A second writer may already have merged this edition. Publish the newest committed
    # snapshot under the same writer lock. A failed file replacement leaves a readable copy.
    with agenda.connection(root, write=True) as db:
        row = db.execute("SELECT document FROM pending WHERE day=?", (day,)).fetchone()
        if row is None:
            return
        path = location(root, day)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.parent.chmod(0o700)
        payload = row[0].encode()
        install_file(path, payload, expected=path.read_bytes() if path.exists() else None)
        if path.read_bytes() != payload:
            raise ValueError("未能核对保存的要点。")
        db.execute("DELETE FROM pending WHERE day=?", (day,))


def save(root, issue, payload):
    validated = _validate(issue, payload)
    day, current = issue["day"], revisions(issue)
    location(root, day)
    count = 0
    with agenda.connection(root, write=True) as db:
        now = dt.datetime.now(LOCAL)
        previous, records = _context(root, day, db, writing=True)
        previous = previous or {"items": [], "revisions": {}}
        legacy = "format" not in previous
        merged = {
            row["id"]: row for row in previous["items"]
            if not legacy or not records.get(row["id"], {}).get("unsaved", True)
        }
        for row in merged.values():
            row.setdefault("fingerprints", {k: previous["revisions"].get(k) for k in row["sources"]})
        candidates = list(_visible(records, day, include_later=True))
        added = set()
        for entry, settling in validated:
            uid, refs = entry["id"], entry["refs"]
            old = records.get(uid)
            if uid == "new":
                _check_new(entry, candidates)
                title = _normalize(entry["title"])
                if title in added and entry.get("distinct") is not True:
                    raise ValueError("请合并本次 items 中重复的新标题，确实不同可加 distinct。")
                added.add(title)
            elif not old or old["last"] > day:
                raise ValueError(f"未找到当期事项 {uid}，请重新 read 核对编号。")
            elif old["state"] == "muted" or old["snooze"] > day:
                continue
            elif old["state"] == "done":
                if settling or entry.get("reopen") is not True or not refs:
                    continue
                agenda.change(db, uid, "reopen", day, now)
            elif _lapsed(old, day):
                raise ValueError(f"事项 {uid} 已超出七天，请重新 read 核对编号。")
            if old and old.get("unsaved"):
                agenda.remember(db, old, old["first"], old["origin"])
            if settling:
                agenda.change(db, uid, "done", day, now, reason=next(iter(refs.values())).strip())
            source = old if settling else entry
            content = {k: source[k] for k in ("kind", "title", "detail", "until")}
            uid, origin = agenda.remember(
                db, {**content, "id": uid}, day, _origins(day, refs), previous=old,
            )
            cited = _origins(day, refs) if refs else origin
            fingerprints = (
                {k: current[k] for k in refs} if refs else merged.get(uid, {}).get("fingerprints", {})
            )
            merged[uid] = {
                "id": uid, **content, "sources": _sources(cited), "from": cited,
                "fingerprints": fingerprints,
            }
            if not settling:
                count += 1
        # The next days only have the store to go by. Keep there which reports have changed since.
        for uid, row in merged.items():
            cited = row.get("fingerprints", {})
            changed = any(current.get(k) != v for k, v in cited.items())
            # Carried on without a quote, it rests on the same old report as before.
            unproven = not cited and records.get(uid, {}).get("stale", False)
            agenda.mark_stale(db, uid, day, changed or unproven)
        doc = {
            "format": 2, "day": day, "edition": edition_id(issue), "revisions": current,
            "known": sorted(set(previous.get("known", previous["revisions"])) | set(current)),
            "items": list(merged.values()), "written": now.strftime("%Y-%m-%d %H:%M"),
        }
        db.execute("INSERT OR REPLACE INTO pending VALUES(?,?)", (day, json.dumps(doc, ensure_ascii=False)))
    _publish(root, day)
    return count


def _current(doc, issue):
    if not doc:
        return False
    if "edition" in doc:
        return doc["edition"] == edition_id(issue)
    return doc["revisions"] == revisions(issue) and not any(
        r.get("state") in ("warning", "stale") for r in issue["rows"]
    )


def _excerpts(issue, doc, records):
    day = issue["day"]
    known = set(doc.get("known", doc["revisions"])) if doc else set()
    if doc:
        cited = {s["key"] for v in doc["items"] for s in v["from"] if s["day"] == day}
        # An entry citing a revised report is flagged. A revised report nobody cited, such as a
        # failed check that later succeeded, has not been looked at yet.
        current = revisions(issue)
        known = {k for k in known if k in cited or current.get(k) == doc["revisions"].get(k)} | cited
    existing = {}
    for r in _visible(records, day, include_later=True):
        existing.setdefault(_normalize(r["title"]), []).append(r)
    used = set()
    for row in issue["rows"]:
        if row["key"] in known:
            continue
        for kind, title, detail in early_entries(row):
            clean = re.sub(r"\s+", " ", detail.replace("**", "").replace("`", "")).strip()
            title = title[:68]
            detail = clean[:158] + ("…" if len(clean) > 158 else "")
            if not detail or (title, detail) in used:
                continue
            used.add((title, detail))
            entry = {
                "kind": kind, "title": title, "detail": detail, "sources": [row["key"]],
                "from": _origins(day, [row["key"]]), "until": "", "excerpt": True,
            }
            entry["id"] = _temporary(day, entry)
            # A heading is often just the sender, so it cannot settle this alone.
            if any(
                r["id"] != entry["id"] and _repeats(r, detail, day)
                for r in existing.get(_normalize(title), [])
            ):
                continue
            yield entry


def _display(entry, record, day, today, current):
    record = record or {}
    state = record.get("state", "open")
    if state == "open" and record.get("snooze", "") > today:
        state = "later"
    origin = entry.get("from") or record["origin"]
    fingerprints = entry.get("fingerprints", {})
    return {
        **{k: entry[k] for k in ("id", "kind", "title", "detail", "until")},
        "sources": _sources(origin), "from": origin,
        "days": agenda.days(record, day), "first": record.get("first", day),
        "state": state, "by": record.get("by", "you"), "reason": record.get("reason", ""),
        "back": bool(record.get("snooze")) and record["snooze"] == day,
        "again": record.get("snooze", "") if state == "later" else "",
        "action": record.get("action") or 0,
        "recheck": bool(record.get("stale")) or any(current.get(k) != v for k, v in fingerprints.items()),
        "excerpt": bool(entry.get("excerpt", False)),
    }


def highlights(root, issue):
    day = issue["day"]
    today = issue.get("today", day)
    history = day < today
    current = revisions(issue)
    with agenda.connection(root) as db:
        doc, records = _context(root, day, db)
    late = [r["key"] for r in issue["rows"] if r.get("state") == "missing" and not history]
    focus = {
        "day": day, "written": doc["written"] if doc else "",
        "partial": not _current(doc, issue) if doc else bool(current),
        # Nothing to do is only true of what was actually read. A connected source that has not
        # arrived today is awaited. One that was never connected is not.
        "gaps": [r["key"] for r in issue["rows"] if r.get("state") in GAPS and r["key"] not in late],
        "waiting": late,
        "items": [], "carry": [], "handled": [], "later": [],
    }
    rows = {}
    if doc:
        for entry in doc["items"]:
            entry.setdefault("fingerprints", {k: doc["revisions"].get(k) for k in entry["sources"]})
            rows[entry["id"]] = entry
    for entry in _excerpts(issue, doc, records):
        rows.setdefault(entry["id"], entry)
    # Keep a marked excerpt reachable for undo, even if its source or wording changed.
    for uid, row in records.items():
        if row["first"] > day:
            continue
        if day in row["seen"] or (not history and row["changed"][:10] == day):
            rows.setdefault(uid, row)
    mentioned = set(rows)
    if not history:
        for row in _visible(records, day):
            if row["state"] == "open":
                rows.setdefault(row["id"], row)
    now = day + " " + issue.get("time", "00:00")
    for uid, entry in rows.items():
        record = records.get(uid)
        if record and not history:
            # The day's file keeps the wording of its time. The record may have been reworded since.
            words = {k: record[k] for k in ("kind", "title", "detail", "until")}
            if any(entry[k] != v for k, v in words.items()):
                # New words come with their own evidence. The old quotes no longer support them.
                entry = {**entry, "from": record["origin"], "fingerprints": {}}
            entry = {**entry, **words}
        item = _display(entry, record, day, today, current)
        if item["recheck"]:
            focus["partial"] = True
        if item["state"] in ("done", "muted"):
            if not history and record["changed"][:10] != day:
                continue
            group = "handled"
        elif history:
            group = "items"
        elif item["state"] == "later":
            group = "later"
        elif uid not in mentioned:
            # Yesterday's news is not unfinished work, and an invitation ends with its deadline.
            # Unless the reader asked to see it again.
            passing = item["kind"] == "watch" or (item["kind"] == "optional" and not item["until"])
            if passing and not record["snooze"]:
                continue
            if item["until"] and item["until"] < now:
                continue
            group = "carry"
        else:
            group = "items"
        focus[group].append(item)
    for group in ("items", "carry", "handled", "later"):
        focus[group].sort(key=lambda v: (KINDS.index(v["kind"]), v["until"] or "9999"))
    if focus["items"] or focus["carry"]:
        focus["status"] = "ready"
    elif focus["later"]:
        focus["status"] = "later"
    elif focus["handled"]:
        focus["status"] = "done"
    else:
        focus["status"] = "clear" if doc else "pending"
    return focus


def with_highlights(root, feed, issue):
    """Only the private edition endpoint can see these entries."""
    focus = highlights(root, issue)
    # Before the first report arrives yesterday is worth another look, unless something is due
    # today, or was put off until today.
    # So does a decision made today, which has to stay in sight to be taken back.
    decided = focus["handled"] or any(
        item["again"] == agenda.shift(issue["day"], 1) for item in focus["later"]
    )
    due = decided or focus["items"] or any(
        item["back"] or item["until"][:10] == issue["day"] for item in focus["carry"]
    )
    if issue["day"] == issue["today"] and not revisions(issue) and not due:
        yesterday = agenda.shift(issue["day"], -1)
        doc = load(root, yesterday)
        if doc and doc["items"]:
            past = highlights(root, feed.edition(yesterday))
            if past["items"]:
                focus = {**past, "status": "recap", "gaps": focus["gaps"], "waiting": focus["waiting"]}
    return {**issue, "focus": focus}


def mark(root, feed, day, item_id, action, expect=None):
    issue = feed.edition()
    if issue["today"] != day or issue["day"] != day:
        raise ValueError("只能处理今天的事项，请回到今天再试。")
    focus = with_highlights(root, feed, issue)["focus"]
    entry = next((
        item for key in ("items", "carry", "later", "handled")
        for item in focus[key] if item["id"] == item_id
    ), None)
    if not entry or focus["status"] == "recap":
        raise ValueError("今天没有这个事项编号，请刷新后再试。")
    agenda.mark(
        root, item_id, action, day=day, now=dt.datetime.now(LOCAL), fallback=entry, expect=expect
    )
    return highlights(root, issue)


def badge(root, feed, own=0):
    """The same number the page shows. `own` counts the reader's own open tasks."""
    issue = with_highlights(root, feed, feed.edition())
    focus, now = issue["focus"], issue["today"] + " " + issue["time"]
    if focus["status"] == "recap":
        return own
    return own + sum(
        item["kind"] in ("do", "check") and not (item["until"] and item["until"] < now)
        for item in focus["items"] + focus["carry"]
    )


def status(root, issue):
    doc = load(root, issue["day"])
    focus = highlights(root, issue)
    return {
        "day": issue["day"], "sources": len(revisions(issue)),
        "items": len(doc["items"]) if doc else 0, "current": _current(doc, issue),
        "open": sum(v["state"] == "open" for v in focus["items"] + focus["carry"]),
        "handled": len(focus["handled"]) + sum(v["state"] in ("done", "muted") for v in focus["items"]),
    }


def command(root, library, args):
    parser = argparse.ArgumentParser(
        prog="./brain briefing", description="整理首页要点：看步骤、读汇总、保存、查状态、生成手机卡片"
    )
    parser.add_argument("action", choices=["guide", "read", "save", "status", "card"])
    parser.add_argument("--day", default="")
    opt = parser.parse_args(args)
    if opt.action == "guide":
        print(Path(__file__).with_name("briefing-guide.md").read_text(encoding="utf-8"))
        return 0
    if opt.action == "card":
        import card
        import progress

        feed = Morning(library)
        print(card.write(root, feed, progress.current(root, library, feed.home)))
        return 0
    issue = Morning(library).edition(opt.day)
    if opt.action == "save":
        count = save(root, issue, json.load(sys.stdin))
        print(f"{issue['day']} 已核对并保存 {count} 条要点。")
    else:
        data = read(root, issue) if opt.action == "read" else status(root, issue)
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0
