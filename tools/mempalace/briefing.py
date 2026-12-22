"""Private front-page digest. Only already published editions are inputs."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from desk import plain, safe_child
from local_answers import LOCAL
from morning import Morning, parse_day

KINDS = ("do", "check", "optional", "watch")


def revisions(issue):
    """Arrival or a correction invalidates just the affected sources."""
    return {
        r["key"]: hashlib.sha256(r["body"].encode()).hexdigest()
        for r in issue["rows"]
        if r.get("body")
    }


def edition_id(issue):
    data = json.dumps([issue["day"], revisions(issue)], sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()[:20]


def location(root, day):
    parse_day(day)
    return safe_child(root, ".second-brain", "briefings", day + ".json")


def line(value, limit):
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= limit
        or len(value.splitlines()) != 1
    ):
        raise ValueError(f"要点应为一行，最多 {limit} 个字符。")
    return value.strip()


def item(data, sources):
    if not isinstance(data, dict) or data.get("kind") not in KINDS:
        raise ValueError("请选择要点类型 do、check、optional 或 watch。")
    until = data.get("until", "")
    if until != "":
        if not isinstance(until, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", until):
            raise ValueError("明确的截止时间应为北京时间 YYYY-MM-DD HH:MM。")
        dt.datetime.strptime(until, "%Y-%m-%d %H:%M")
    if not isinstance(sources, list) or not sources or not all(isinstance(k, str) for k in sources):
        raise ValueError("每条要点都需要出处。")
    return {
        "kind": data["kind"],
        "title": line(data.get("title"), 48),
        "detail": line(data.get("detail"), 150),
        "sources": sources,
        "until": until,
    }


def save(root, issue, payload):
    day = issue["day"]
    current = revisions(issue)
    if (
        not isinstance(payload, dict)
        or payload.get("day") != day
        or payload.get("edition") != edition_id(issue)
    ):
        raise ValueError("汇总日期或来源有变化，请重新读取当期再整理。")
    entries = payload.get("items")
    if not current or not isinstance(entries, list) or not 1 <= len(entries) <= 10:
        raise ValueError("请根据当期有效来源提供 1 至 10 条要点。")
    evidence = {r["key"]: plain(r["body"]) for r in issue["rows"] if r.get("body")}
    validated = []
    for entry in entries:
        refs = entry.get("refs") if isinstance(entry, dict) else None
        if not isinstance(refs, dict) or not refs.keys() <= current.keys():
            raise ValueError("仅可引用当期可读的总结。")
        for key, quote in refs.items():
            excerpt = plain(line(quote, 80))
            if len(excerpt) < 4 or excerpt not in evidence[key]:
                raise ValueError(f"请核对 {key} 原句，至少引用 4 个连续字符。")
        validated.append(item(entry, list(refs)))
    if len({v["title"] for v in validated}) != len(validated):
        raise ValueError("请合并标题重复的要点。")
    doc = {
        "day": day,
        "revisions": current,
        "items": validated,
        "written": dt.datetime.now(LOCAL).strftime("%Y-%m-%d %H:%M"),
    }
    path = location(root, day)
    path.parent.parent.mkdir(mode=0o700, exist_ok=True)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(doc, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    if load(root, day) != doc:
        raise ValueError("未能核对保存的要点。")
    return len(validated)


def load(root, day):
    try:
        path = location(root, day)
        if not path.is_file() or path.stat().st_size > 65536:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if (
            data["day"] != day
            or not isinstance(data["revisions"], dict)
            or not 1 <= len(data["items"]) <= 10
        ):
            return None
        dt.datetime.strptime(data["written"], "%Y-%m-%d %H:%M")
        data["items"] = [item(v, v["sources"]) for v in data["items"]]
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None


def command(root, library, args):
    parser = argparse.ArgumentParser(
        prog="./brain briefing", description="读取定时汇总或核对并保存首页要点"
    )
    parser.add_argument("action", choices=["read", "save", "status"])
    parser.add_argument("--day", default="")
    opt = parser.parse_args(args)
    issue = Morning(library).edition(opt.day)
    day = issue["day"]
    if opt.action == "read":
        rows = []
        for r in issue["rows"]:
            row = {
                k: v
                for k, v in r.items()
                if k in ("key", "label", "state", "period", "message", "stamp")
            }
            if r.get("body"):
                row["body"] = for_summary(r["body"])
            rows.append(row)
        print(
            json.dumps(
                {"day": day, "edition": edition_id(issue), "reports": rows},
                ensure_ascii=False,
                indent=2,
            )
        )
    elif opt.action == "save":
        count = save(root, issue, json.load(sys.stdin))
        print(f"{day} 已核对并保存 {count} 条要点。")
    else:
        doc = load(root, day)
        print(
            json.dumps(
                {
                    "day": day,
                    "sources": len(revisions(issue)),
                    "items": len(doc["items"]) if doc else 0,
                    "current": bool(doc and doc["revisions"] == revisions(issue)),
                }
            )
        )
    return 0


def for_summary(body):
    """Remove navigation, common identifiers and codes before automatic synthesis."""
    text = re.sub(r"\[([^\]\n]+)\]\([^)\n]+\)", r"\1", body)
    text = re.sub(r"<?https?://[^\s<>]+>?|wxid_[\w-]+|\d+@chatroom|[\w.+-]+@[\w.-]+", "", text)
    text = re.sub(
        r"(?:验证码|邀请码|新码|提取码|密码|口令|访问码)(?:是|为|[：:])?\s*[`\x22]?\s*[a-zA-Z0-9_-]{4,}[`\x22]?",
        "〔已隐藏口令〕",
        text,
    )
    return re.sub(
        r"(?m)^\s*(?:—+|出处[：:])\s*(.+?)\s*·\s*\d\d?-\d\d?\s+\d\d?:\d\d.*$",
        r"— \1",
        text,
    )


def early_entries(row):
    """Keep explicit requests visible before synthesis. Never infer obligations from headlines."""
    source = row["key"]
    if (
        not row.get("body")
        or row["state"] == "warning"
        or source not in ("canvas", "mail", "groups")
    ):
        return
    body = for_summary(row["body"])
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


def highlights(root, issue):
    day = issue["day"]
    doc = load(root, day)
    current = revisions(issue)
    matching = {k for k, v in current.items() if doc and doc["revisions"].get(k) == v}
    rows = [v for v in doc["items"] if set(v["sources"]) <= matching] if doc else []
    for row in issue["rows"]:
        if row["key"] in matching:
            continue
        for kind, title, detail in early_entries(row):
            clean = re.sub(r"\s+", " ", detail.replace("**", "").replace("`", "")).strip()
            if not clean or any(v["title"] == title and v["detail"] == clean for v in rows):
                continue
            rows.append(
                {
                    "kind": kind,
                    "title": title[:68],
                    "detail": clean[:158] + ("…" if len(clean) > 158 else ""),
                    "sources": [row["key"]],
                    "until": "",
                    "excerpt": True,
                }
            )
    rows.sort(key=lambda v: (KINDS.index(v["kind"]), v["until"] or "9999"))
    return {
        "day": day,
        "written": doc["written"] if matching else "",
        "partial": bool(current.keys() - matching),
        "items": rows,
    }


def with_highlights(root, feed, issue):
    """The home strip must stay metadata-only. Call only in the private edition endpoint."""
    focus = highlights(root, issue)
    if issue["day"] == issue["today"] and not revisions(issue):
        yesterday = (parse_day(issue["day"]) - dt.timedelta(days=1)).isoformat()
        if load(root, yesterday):
            previous = highlights(root, feed.edition(yesterday))
            if previous["items"] and previous["written"]:
                focus = previous
    return {**issue, "focus": focus}
