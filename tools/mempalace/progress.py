"""Project updates grounded in final answers from explicitly mapped local workspaces."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from contextlib import closing
from pathlib import Path

import yaml

import agenda
import briefing
import catalog
import local_answers as local
from desk import Desk, install_file, plain, safe_child
from morning import parse_day
from workspace import Reach

START = "<!-- progress:start -->"
END = "<!-- progress:end -->"


def _pages(library):
    return {
        p["project"]: p for p in library.home()["projects"]
        if p.get("project") and p.get("role") == "project" and not p.get("private")
    }


def _projects(root, library, home):
    path = safe_child(root, ".second-brain", "projects.json")
    if not path.exists():
        return {}
    config = json.loads(path.read_bytes())
    if not isinstance(config, dict):
        raise ValueError("projects.json 应按项目编号列出对应的目录。")
    pages = _pages(library)
    result = {}
    for key, folders in config.items():
        if key not in pages:
            continue
        if not isinstance(folders, list):
            raise ValueError("每个项目的目录应为数组。")
        paths = []
        for name in folders:
            if not isinstance(name, str) or not (name.startswith("~/") or Path(name).is_absolute()):
                raise ValueError("项目目录应为绝对路径或以 ~/ 开头。")
            folder = home / name[2:] if name.startswith("~/") else Path(name)
            paths.append(folder.resolve())
        result[key] = (pages[key], paths)
    return result


def _matches(info, folders):
    workspace = info["workspace"]
    if not workspace:
        return False
    path = Path(workspace).resolve()
    return any(path.is_relative_to(folder) for folder in folders)


def _latest(root):
    with agenda.connection(root) as db:
        if db is None:
            return {}
        rows = {r["project"]: dict(r) for r in db.execute("""
            SELECT * FROM progress WHERE (project,day) IN
              (SELECT project,max(day) FROM progress GROUP BY project)
        """)}
        for key, row in rows.items():
            # When it was written down and how far had been read are two things. After a source
            # failed to open, reading resumes from further back.
            row["read"] = agenda.read_until(db, "project " + key) or dt.datetime.fromisoformat(row["saved"])
        return rows


FULL = 3  # Newest answers per conversation shown at length. Older ones keep their opening.


def _recent(home, info, ref, start, now, *, quote=None, failed=None):
    results = []
    try:
        with closing(local.answers(home, info, ref)) as messages:
            for answer in messages:
                when = dt.datetime.fromisoformat(answer["time"])
                if when <= start:
                    break
                if when > now:
                    continue
                text = briefing.for_summary(answer["body"])[:1800]
                if not text.strip():
                    continue
                # What is shown has its line breaks folded and its links reduced to their words.
                if quote and ("〔已隐藏" in quote or plain(quote) not in plain(text)):
                    continue
                results.append({"time": answer["time"], "body": text})
                if quote:
                    break
                if len(results) > FULL:
                    results[-1]["body"] = _opening(text)
    except local.ERRORS:
        if failed is not None:
            failed.append(info["via"])
        return []
    return results


def _opening(text):
    line = " ".join(text.split())
    return line[:160] + ("…" if len(line) > 160 else "")


def _summary(page):
    return {
        "project": page["project"], "title": page["title"], "summary": page.get("summary") or "",
        "next_step": page.get("next_step") or "", "updated": page.get("updated") or page.get("date", ""),
    }


def read(root, library, home, now):
    now = now.astimezone(local.LOCAL)
    projects = _projects(root, library, home)
    # `until` marks what this reading covered. Answers that arrive while the summary is being
    # written come after it, so the next reading still sees them.
    result = {"day": now.date().isoformat(), "until": now.isoformat(timespec="seconds"), "projects": []}
    if not projects:
        return result
    latest = _latest(root)
    catalogue, failed = local._catalogue(home)
    window = now - dt.timedelta(hours=48)
    for key, (page, folders) in projects.items():
        previous = latest.get(key)
        start = window
        if previous:
            start = max(start, previous["read"])
        conversations = []
        for info, ref in catalogue.values():
            if not _matches(info, folders):
                continue
            answers = _recent(home, info, ref, start, now, failed=failed)
            if answers:
                conversations.append({
                    **{k: local.shared(info)[k] for k in ("id", "title", "via")},
                    "time": answers[0]["time"], "answers": answers,
                })
        conversations.sort(key=lambda row: row["time"], reverse=True)
        # Everything since the last reading appears at least as one line. Saving moves the
        # starting point, so whatever were left out here would never be seen again.
        for row in conversations[6:]:
            for answer in row["answers"]:
                answer["body"] = _opening(answer["body"])
        result["projects"].append({
            **_summary(page),
            "last": {k: previous[k] for k in ("day", "progress", "next")} if previous else None,
            "conversations": conversations,
        })
    return _unfinished(result, failed, window)


def _unfinished(result, failed, start):
    """A source that could not be opened has not been read. Leave the mark where it was, so the
    next run goes over the same stretch instead of never seeing it."""
    if failed:
        result["until"] = start.isoformat(timespec="seconds")
        result["unavailable"] = sorted(set(failed))
    return result


def reading_time(payload, now, command):
    """How far the reading behind this payload got. Later answers belong to the next one."""
    try:
        until = dt.datetime.fromisoformat(payload["until"]).astimezone(local.LOCAL)
        if now - dt.timedelta(days=8) <= until <= now:
            return until
    except (KeyError, TypeError, ValueError):
        pass
    raise ValueError(f"请原样复制 {command} 返回的 until。")


def save(root, library, home, payload, now):
    now = now.astimezone(local.LOCAL)
    day = now.date().isoformat()
    if not isinstance(payload, dict) or payload.get("day") != day or not isinstance(payload.get("projects"), list):
        raise ValueError("请按北京时间填写今天的 day 和 projects 数组。")
    until = reading_time(payload, now, "projects read")
    projects = _projects(root, library, home)
    if not payload["projects"]:
        return 0
    catalogue, _ = local._catalogue(home) if projects else ({}, [])
    latest = _latest(root)
    updates = {}
    for entry in payload["projects"]:
        key = entry.get("project") if isinstance(entry, dict) else None
        if not isinstance(key, str) or key not in projects or key in updates:
            raise ValueError("请使用 projects read 返回的项目编号，每个项目只写一次。")
        text = agenda.short(entry.get("progress"), "progress", 40)
        following = agenda.short(entry.get("next"), "next", 40)
        refs = entry.get("refs")
        if type(entry.get("outdated")) is not bool or not isinstance(refs, dict) or not refs:
            raise ValueError("请提供布尔值 outdated 和有引文的 refs。")
        checked = []
        for uid, quote in refs.items():
            info, ref = catalogue.get(uid, (None, None))
            if not info or not _matches(info, projects[key][1]):
                raise ValueError("请引用属于这个项目的本机对话编号。")
            quote = briefing.line(quote, 80, "引文")
            # A same-day correction can still cite the answers used in the previous save.
            messages = _recent(home, info, ref, now - dt.timedelta(hours=48), now, quote=quote)
            if len(plain(quote)) < 4 or not messages:
                raise ValueError(f"请从 {uid} 的最终答复中连续引用 4 至 80 个字符。")
            checked.append({
                **{k: local.shared(info)[k] for k in ("id", "title", "via")},
                "time": messages[0]["time"], "quote": quote,
            })
        previous = latest.get(key)
        newest = max(dt.datetime.fromisoformat(ref["time"]) for ref in checked)
        if previous and previous["day"] == day and any(
            dt.datetime.fromisoformat(ref["time"]) > newest
            for ref in json.loads(previous["refs"]) if ref.get("time")
        ):
            raise ValueError(f"{key} 刚按更新的答复记过，请重新 read 再写。")
        # Correcting today's entry may reuse its evidence. A new day needs something new.
        if previous and previous["day"] != day and all(
            dt.datetime.fromisoformat(ref["time"]) <= previous["read"]
            for ref in checked
        ):
            raise ValueError(f"{key} 在上次记录之后没有新的答复，这次不用写。")
        updates[key] = (
            key, day, text, following, entry["outdated"], json.dumps(checked),
            (until if now - until < dt.timedelta(hours=12) else now).isoformat(timespec="seconds"),
        )
    with agenda.connection(root, write=True) as db:
        db.executemany(
            """INSERT INTO progress(project,day,progress,next,outdated,refs,saved)
               VALUES(?,?,?,?,?,?,?) ON CONFLICT(project,day) DO UPDATE SET
               progress=excluded.progress, next=excluded.next, outdated=excluded.outdated,
               refs=excluded.refs, saved=excluded.saved,
               adopted=CASE WHEN progress=excluded.progress AND next=excluded.next
                            AND refs=excluded.refs THEN adopted ELSE 0 END""",
            updates.values(),
        )
        for key in updates:
            agenda.mark_read(db, "project " + key, until)
    return len(updates)


def _standing(root, page, row):
    """The daily record, unless the page itself was edited later. Then the page is the newer word.
    Both carry a day only. Within one day the file's own time decides."""
    if not row:
        return None
    written = str(_summary(page)["updated"])[:10]
    # Adopting it edits the page as well, at a time that was noted. Older entries only say yes.
    if written != row["day"] or row["adopted"] == 1:
        return row if written <= row["day"] else None
    try:
        edited = safe_child(root, *Path(page["vault_path"]).parts).stat().st_mtime
    except (OSError, ValueError):
        return row
    known = row["adopted"] + 2 if row["adopted"] else dt.datetime.fromisoformat(row["saved"]).timestamp()
    return row if edited <= known else None


def newer(root, library):
    """What is known since a project page was written, by its path. An agent that opens the page
    any other way would otherwise repeat a finished step as the next one."""
    latest, result = _latest(root), {}
    for key, page in _pages(library).items():
        row = _standing(root, page, latest.get(key))
        if not row:
            continue
        written = str(_summary(page)["updated"])[:10]
        result[page["vault_path"]] = {
            "day": row["day"],
            "progress": briefing.hide_codes(row["progress"]),
            "next": briefing.hide_codes(row["next"]),
            "from": [f"{r['time'][:10]} 对话「{r['title']}」（{r['id']}）" for r in json.loads(row["refs"])],
            "note": "这些已经写进这一页的「近况」。" if row["adopted"]
            else f"这一页写于 {written}，之后有这些进展，以这里为准。",
        }
    return result


def _finished(root, library):
    """Whether the reader has ticked off a next step, by project, the day it was written and its
    words. The same rule as projectStep in the page."""
    tasks = [n for n in Desk(library, root).snapshot()["notes"] if n["kind"] == "待办" and n["done"]]

    def covered(page, written, step):
        return any(
            n["project"] == page["project"] and n["source"] == page["vault_path"]
            and (written < n["created"][:10] or (written == n["created"][:10] and n["text"].strip() == step.strip()))
            for n in tasks
        )

    return covered


def brief(root, library, home):
    """Each project in two sentences. Fast enough to run at the start of every session."""
    latest, folders = _latest(root), _projects(root, library, home)
    result, finished = [], _finished(root, library)
    for key, page in _pages(library).items():
        base, row = _summary(page), _standing(root, page, latest.get(key))
        written, step = (row["day"], row["next"]) if row else (str(base["updated"])[:10], base["next_step"])
        entry = {
            "project": key, "title": page["title"], "page": page["vault_path"],
            "progress": briefing.hide_codes(row["progress"] if row else base["summary"]),
            "next": "" if finished(page, written, step) else briefing.hide_codes(step),
            "day": row["day"] if row else str(base["updated"])[:10],
        }
        if key in folders and folders[key][1]:
            path = folders[key][1][0]
            entry["folder"] = f"~/{path.relative_to(home.home).as_posix()}" if path.is_relative_to(home.home) else str(path)
        result.append(entry)
    return sorted(result, key=lambda entry: entry["day"], reverse=True)


def current(root, library, home):
    projects = _projects(root, library, home)
    if not projects:
        return []
    latest = _latest(root)
    catalogue, _ = local._catalogue(home)
    running = local.running(home, with_time=True)
    result, finished = [], _finished(root, library)
    for key, (page, folders) in projects.items():
        active = [r for r in running if _matches(r, folders)]
        recent = max(
            (info for info, _ in catalogue.values() if _matches(info, folders)),
            key=lambda info: info["time"], default={},
        )
        live = active[0] if active else recent
        fallback = _summary(page)
        previous = _standing(root, page, latest.get(key)) or {}
        written, step = previous.get("day", str(fallback["updated"])[:10]), previous.get("next", fallback["next_step"])
        result.append({
            "project": key, "title": page["title"], "page": page["vault_path"],
            "progress": previous.get("progress", fallback["summary"]),
            "next": "" if finished(page, written, step) else step,
            "outdated": bool(previous.get("outdated")) and not previous.get("adopted"),
            "day": previous.get("day", fallback["updated"]),
            "refs": [
                {k: ref[k] for k in ("id", "title", "via", "time")}
                for ref in json.loads(previous.get("refs", "[]"))
            ],
            "adopted": bool(previous.get("adopted")),
            "live": {"running": len(active), "time": live.get("time", "")},
        })
    return result


def _rewrite(raw, project, day, following, line):
    """Splice scalar values by YAML source offsets. Preserve remarks, quoting elsewhere and CRLF."""
    text = raw.decode("utf-8")
    header = re.match(r"\A\ufeff?---(\r?\n)(.*?)^---[ \t]*\r?\n", text, re.M | re.S)
    if not header:
        raise ValueError("项目页缺少有效的页头。")
    nl, front = header.groups()
    try:
        data = yaml.safe_load(front)
        mapping = yaml.compose(front, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        raise ValueError("项目页页头无法解析，请检查原文。") from None
    # The index may be older than the file. Apply its visibility rules to the current text.
    data = data if isinstance(data, dict) else {}
    if (
        data.get("project") != project
        or data.get("entity_type") != "project"
        or catalog.is_private_page(data)
    ):
        raise ValueError("项目页身份或可见性已变化，请刷新。")
    if str(data.get("updated"))[:10] > day:
        raise ValueError("项目页在这次核对之后又改过，等下一次核对再写。")
    edits = []
    replacements = {"next_step": json.dumps(following, ensure_ascii=False), "updated": day}
    for key, value in mapping.value:
        if key.value not in replacements:
            continue
        if (not isinstance(value, yaml.ScalarNode) or key.start_mark.line != value.start_mark.line
                or value.start_mark.line != value.end_mark.line):
            raise ValueError("next_step 和 updated 须为单行字段。")
        offset = header.start(2)
        edits.append((offset + value.start_mark.index, offset + value.end_mark.index,
                      replacements.pop(key.value)))
    if replacements:
        raise ValueError("请检查项目页的 next_step 和 updated 单行字段。")
    top, body = text[:header.end()], text[header.end():]
    for start, end, replacement in reversed(edits):
        # An empty value starts right behind its colon.
        top = top[:start] + (" " if top[start - 1] == ":" else "") + replacement + top[end:]
    try:
        written = yaml.safe_load(top[header.start(2):header.end(2) + len(top) - header.end()])
        if written["next_step"] != following or str(written["updated"]) != day:
            raise ValueError
    except (yaml.YAMLError, ValueError, TypeError, KeyError):
        raise ValueError("写入后项目页页头会读不出来，请先检查原文。") from None
    if START in body or END in body:
        if body.count(START) != 1 or body.count(END) != 1 or body.index(START) > body.index(END):
            raise ValueError("请核对项目页的近况区块标记。")
        pos = body.index(END)
        if line not in body[body.index(START):pos].splitlines():
            prefix = "" if body[:pos].endswith("\n") else nl
            body = body[:pos] + prefix + line + nl + body[pos:]
    else:
        heading = re.search(r"(?m)^#[ \t]+[^\r\n]+", body)
        if not heading:
            raise ValueError("项目页缺少一级标题。")
        pos = heading.end()
        block = nl.join(["", "", "## 近况", "", START, line, END])
        body = body[:pos] + block + body[pos:]
    return (top + body).encode(), str(data.get("next_step") or "")


def adopt(root, library, project, day, *, token=""):
    """Without a token, show what would be written. With one, write exactly what was shown."""
    if not isinstance(day, str) or not isinstance(project, str):
        raise ValueError("请选择项目和进展日期。")
    parse_day(day)
    page = _pages(library).get(project)
    if not page:
        raise ValueError("只能更新可见的非私人项目页。")
    relative = Path(page["vault_path"])
    if not relative.parts or relative.parts[0] != "wiki" or ".." in relative.parts or relative.suffix != ".md":
        raise ValueError("项目页路径无效。")
    path = safe_child(root, *relative.parts)
    with agenda.connection(root, write=bool(token)) as db:
        row = db.execute(
            "SELECT * FROM progress WHERE project=? AND day=?", (project, day)
        ).fetchone() if db else None
        if not row:
            raise ValueError("没有这一天的项目进展。")
        titles = "、".join(ref["title"] for ref in json.loads(row["refs"]))
        line = f"- {day} {row['progress'].rstrip('。')}。下一步：{row['next']}（依据：{titles}）"
        if START in line or END in line:
            raise ValueError("进展不能包含近况区块标记。")
        raw = path.read_bytes()
        payload, before = _rewrite(raw, project, day, row["next"], line)
        seal = hashlib.sha256(raw + b"\0" + payload).hexdigest()
        result = {"line": line, "before": before, "next": row["next"], "token": seal}
        if not token or row["adopted"]:
            return result
        if token != seal:
            raise ValueError("进展或项目页刚有变化，请重新看一遍再写。")
        log = safe_child(root, "wiki", "log.md")
        before = log.read_bytes() if log.exists() else None
        nl = "\r\n" if b"\r\n" in (before or b"") else "\n"
        link = relative.relative_to("wiki").with_suffix("").as_posix()
        note = nl.join(["", f"## {day} update | {project}", "", f"- 更新 [[{link}]] 的近况和下一步。", ""])
        archive = safe_child(root, ".second-brain", "revisions", "pages")
        archive.mkdir(mode=0o700, parents=True, exist_ok=True)
        backup = safe_child(archive, f"{path.stem}-{hashlib.sha256(raw).hexdigest()}.md")
        install_file(backup, raw)
        install_file(path, payload, expected=raw)
        try:
            install_file(log, (before or b"") + note.encode(), expected=before)
        except (OSError, ValueError):
            install_file(path, raw, expected=payload)
            raise
        db.execute(
            "UPDATE progress SET adopted=? WHERE project=? AND day=?", (int(path.stat().st_mtime), project, day)
        )
        return result


def command(root, library, args):
    parser = argparse.ArgumentParser(prog="./brain projects", description="按本机对话核对项目进展")
    parser.add_argument("action", choices=["read", "save", "status"])
    opt = parser.parse_args(args)
    now, home = dt.datetime.now(local.LOCAL), Reach(root)
    if opt.action == "save":
        count = save(root, library, home, json.load(sys.stdin), now)
        print(f"{now.date()} 已核对并保存 {count} 个项目。")
    else:
        data = read(root, library, home, now) if opt.action == "read" else {
            "day": now.date().isoformat(), "projects": current(root, library, home),
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0
