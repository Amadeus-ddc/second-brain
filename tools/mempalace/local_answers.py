"""Local conversation metadata and final answers. Never publish a workspace path."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import mmap
import re
import sqlite3
from collections import Counter
from contextlib import closing
from functools import lru_cache
from pathlib import Path

LOCAL = dt.timezone(dt.timedelta(hours=8))
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
PAGE = 12
EXPORTS = ("codex", "claude", "gemini", "other")
ERRORS = (OSError, ValueError, sqlite3.Error, KeyError, TypeError, AttributeError, OverflowError)


def local_time(value):
    if isinstance(value, (float, int)):
        date = dt.datetime.fromtimestamp(value, LOCAL)
    else:
        date = dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(LOCAL)
    return date.isoformat(timespec="seconds")


def readable(path, folder):
    return (
        path.is_absolute() and path.is_relative_to(folder) and path.resolve() == path and path.is_file()
    )


def database(path):
    if not readable(path, path.parent):
        raise FileNotFoundError
    db = sqlite3.connect(path.as_uri() + "?mode=ro", timeout=1, uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA temp_store=MEMORY")
    db.execute("PRAGMA query_only=ON")
    return closing(db)


def versioned_db(home, stem):
    folder = home / ".codex"
    versions = {
        int(number): path
        for path in folder.glob(stem + "_*.sqlite")
        if (number := path.stem.removeprefix(stem + "_")).isdigit()
    }
    if not versions:
        raise FileNotFoundError
    return database(versions[max(versions)])


def codex_db(home):
    return versioned_db(home, "state")


def t3_db(home):
    return database(home / ".t3/userdata/statev2.sqlite")


def _automation(home, name):
    file = home / ".codex/automations" / name / "automation.toml"
    if not readable(file, home / ".codex/automations"):
        raise FileNotFoundError
    text = file.read_text()
    target = re.search(r'(?m)^target_thread_id\s*=\s*"([a-f0-9-]+)"\s*$', text)
    if not target or not UUID.fullmatch(target[1]):
        raise ValueError("没有本地任务对话")
    return target[1], text


def profile(home, name):
    identifier, text = _automation(home, name)
    return identifier, bool(re.search(r'(?m)^status\s*=\s*"ACTIVE"\s*$', text))


def history_db(home):
    return versioned_db(home, "thread_history")


def _codex_rows(db, threads):
    """Use the final-item pointer even when the original rollout is compressed."""
    return db.execute(
        """
        SELECT t.thread_id, t.completed_at, json_extract(i.item_json,'$.text') answer
        FROM thread_turns t JOIN thread_items i
          ON i.thread_id=t.thread_id AND i.turn_id=t.turn_id AND i.item_id=t.final_agent_item_id
        WHERE t.status='completed' AND t.completed_at IS NOT NULL
          AND t.thread_id IN (SELECT value FROM json_each(?))
          AND i.item_type='agentMessage'
          AND coalesce(json_extract(i.item_json,'$.phase'),'final_answer')='final_answer'
        ORDER BY t.completed_at DESC,t.rollout_ordinal DESC
        """, (json.dumps(threads),),
    )


def codex_answers(home, identifier):
    with history_db(home) as db:
        for row in _codex_rows(db, [identifier]):
            if isinstance(row["answer"], str) and row["answer"].strip():
                yield local_time(row["completed_at"]), row["answer"]


def clean(text):
    # Model-specific footer and UI directives have no meaning in this reader.
    text = re.sub(r"<oai-mem-citation>[\s\S]*?(?:</oai-mem-citation>|$)", "", text)
    text = re.sub(r"(?m)^:::[a-z]+\{[^\n]*\}\s*$|^:::\s*$|^::[a-z][-a-z]*\{[^\n]*\}\s*$", "", text)
    return re.sub(r"[^\n]*", "", text).strip()


@lru_cache(maxsize=512)
def _claude_finals(path, mtime, size):
    """Newest first. Jump between candidate lines, a transcript can be a hundred megabytes."""
    answers = []
    if not size:
        return ()
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        stop = 0
        while (at := data.find(b'"end_turn"', stop)) >= 0:
            start = data.rfind(b"\n", 0, at) + 1
            stop = data.find(b"\n", at)
            stop = stop if stop >= 0 else len(data)
            try:
                event = json.loads(data[start:stop])
                msg = event.get("message") or {}
                if (
                    event.get("type") != "assistant"
                    or event.get("isSidechain")
                    or msg.get("role") != "assistant"
                    or msg.get("stop_reason") != "end_turn"
                    or msg.get("model") == "<synthetic>"
                ):
                    continue
                value = "\n\n".join(item["text"] for item in msg["content"] if item["type"] == "text")
                if value.strip():
                    answers.append((local_time(event["timestamp"]), value))
            except ERRORS:
                continue
    return tuple(reversed(answers))


def claude_answers(path):
    """Only terminal text blocks in the selected main conversation, never thinking or tool results."""
    info = path.stat()
    yield from _claude_finals(path, info.st_mtime_ns, info.st_size)


def _workspace(value):
    return value if isinstance(value, str) and Path(value).is_absolute() else ""


UNNAMED = "未命名对话"
LINK = re.compile(r"\[[^\]\n]*\]\(https?://([^/\s)?#]+)[^)\s]*\)|https?://([^/\s)…?#]+)\S*")


# A label, then whatever a report puts before the secret: emphasis, a remark in brackets,
# "是", "：" or a table bar. Without any of those, only something with a digit counts.
_LABEL = (
    r"(?:\*\*|__)?(?:验证码|校验码|动态码|邀请码|兑换码|激活码|取件码|提取码|访问码|新码|密码|口令|暗号"
    r"|\bpass(?:word|code)|\b(?:verification|invite|access|security|login) code|\bOTP|\bPIN)"
    r"[*_`]*\s*(?:[（(][^（()）\n]{0,14}[）)])?[*_\s]*"
)
_LINK = r"(?:(?:是|为|is\b|[：:=|])[*_\s]*)"
_QUOTED = r"[`\"'“‘「『（(*_]+[^\s`\"'“”‘’「」『』（）()*]{2,40}[`\"'”’」』）)*_]*"
_BARE = r"[a-zA-Z0-9][a-zA-Z0-9!@#$%^&*._+=~?-]{3,}"
CODE = re.compile(
    rf"{_LABEL}(?:{_LINK}*{_QUOTED}|{_LINK}+{_BARE}|(?=\S*\d){_BARE}|[：:][*_\s]*[\u4e00-\u9fff]{{2,12}})",
    re.IGNORECASE,
)


def hide_codes(text):
    return CODE.sub("〔已隐藏口令〕", text)


def _bad_title(value):
    return (
        not value or UUID.fullmatch(value.lower())
        or value.startswith(("/", "~/", "-Users-", "-home-", "# Files mentioned by the user",
                             "# AGENTS.md", "<", "Automation:", "# Applications mentioned",
                             "http://", "https://", "[http"))
        # A folder as a path, or the way Claude Code writes one: -Users-name-books, C--books.
        or re.match(r"^(?:[a-zA-Z]:[\\/]|(?:[a-zA-Z]-)?-\w)", value)
    )


def wanted(query):
    """The words to look for. Quotation marks keep a phrase in one piece."""
    text = " ".join(query.split()) if isinstance(query, str) else ""
    if not 1 <= len(text) <= 80:
        raise ValueError("请输入 1 至 80 字的关键词。")
    phrase = re.fullmatch(r"[\"“「](.+)[\"”」]", text)
    words = [phrase[1].strip()] if phrase else text.split(" ")
    return list(dict.fromkeys(w.casefold() for w in words if w))[:8] or [text.casefold()]


def best(hits, words):
    """Only what has every word. Without any, the closest, saying which words are missing."""
    full = [hit for hit in hits if not hit["missing"]]
    if full:
        for hit in full:
            del hit["missing"]
        return full
    return sorted(hits, key=lambda hit: len(hit["missing"])) if len(words) > 1 else []


def _title(value, first=""):
    """What to show, and whether it is cut from the user's own first message."""
    value = " ".join((value or "").split())
    opening = value.rstrip(".… ")
    # Without a generated name, both Codex and T3 store the first message itself as the title.
    # An index that does not keep that message cannot rule it out.
    quoted = bool(opening) and (first is None or " ".join(first.split()).startswith(opening))
    if _bad_title(value):
        attached = (first or "").startswith("# Files mentioned by the user")
        first = re.sub(r"(?s)^# Files mentioned by the user.*?# My request for Codex:\s*", "", first or "")
        line = next((v for v in (" ".join(LINK.sub(" ", v).split()) for v in first.splitlines()) if v), "")
        link = LINK.match(value) or (not line and LINK.search(first))
        value = "" if _bad_title(line) else re.split(r"(?<=[。！？!?])", line, 1)[0][:40]
        quoted = bool(value)
        if link:
            value = f"{value or '链接'}（{(link[1] or link[2]).removeprefix('www.')}）"
        elif not value and attached:
            value = "图片提问"
    return value or UNNAMED, quoted


@lru_cache(maxsize=4096)
def _claude_info(path, mtime, size):
    """Decode only candidate lines. A custom title can precede a very large last turn."""
    custom = first = cwd = ""
    if not size:
        return custom, first, cwd
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        end = len(data)
        while (at := data.rfind(b'"custom-title"', 0, end)) >= 0:
            end = data.rfind(b"\n", 0, at) + 1
            stop = data.find(b"\n", at)
            try:
                event = json.loads(data[end:stop if stop >= 0 else len(data)])
                if event.get("type") == "custom-title" and isinstance(event.get("customTitle"), str):
                    custom = event["customTitle"]
                    break
            except ERRORS:
                continue
        start = 0
        while start < len(data) and not (first and cwd):
            stop = data.find(b"\n", start)
            if stop < 0:
                stop = len(data)
            pos, start = start, stop + 1
            if (cwd or data.find(b'"cwd"', pos, stop) < 0) and data.find(b'"user"', pos, stop) < 0:
                continue
            try:
                event = json.loads(data[pos:stop])
                if event.get("isSidechain"):
                    continue
                cwd = cwd or _workspace(event.get("cwd"))
                if first or event.get("type") != "user" or event.get("isMeta"):
                    continue
                content = event["message"]["content"]
                if isinstance(content, list):
                    content = " ".join(v["text"] for v in content if v.get("type") == "text")
                if isinstance(content, str) and not content.startswith("<"):
                    first = content.strip()
            except ERRORS:
                continue
    return custom, first[:4096], cwd


def _key(backend, identifier):
    return hashlib.sha256(f"{backend}:{identifier}".encode()).hexdigest()[:24]


def _t3_threads(db, status):
    # Older databases lack project metadata. Keep those conversations readable.
    columns = {r[1] for r in db.execute("PRAGMA table_info(orchestration_v2_projection_threads)")}
    projects = {r[1] for r in db.execute("PRAGMA table_info(projection_projects)")}
    workspace, join = "''", ""
    if "project_id" in columns and "workspace_root" in projects:
        workspace = "p.workspace_root"
        join = "LEFT JOIN projection_projects p ON p.project_id=t.project_id"
    for row in db.execute(f"""
        SELECT t.thread_id,t.default_provider,t.title,t.updated_at,{workspace} workspace
        FROM orchestration_v2_projection_threads t {join}
        WHERE t.deleted_at IS NULL AND t.archived_at IS NULL AND t.default_provider IN ('codex','claudeAgent','antigravity')
          AND t.thread_id NOT LIKE 'import:%' AND t.thread_id NOT LIKE 'mcp:%'
          AND t.thread_id NOT LIKE 'thread:dele%' AND t.thread_id NOT LIKE 'thread:subagent:%'
          AND NOT EXISTS (SELECT 1 FROM scheduled_tasks s WHERE s.thread_id=t.thread_id)
          AND EXISTS (SELECT 1 FROM orchestration_v2_projection_runs r
               WHERE r.thread_id=t.thread_id AND r.status=?)
        ORDER BY t.updated_at DESC
    """, (status,)):
        first = db.execute("""
            SELECT json_extract(payload_json,'$.text') FROM orchestration_v2_projection_messages
            WHERE thread_id=? AND role='user' ORDER BY created_at,rowid LIMIT 1
        """, (row["thread_id"],)).fetchone()
        yield {**row, "first": (first[0] if first else "") or ""}


def running(home, *, with_time=False):
    if not home.allows("t3"):
        return []
    try:
        with t3_db(home) as db:
            result = []
            for r in _t3_threads(db, "running"):
                title, quoted = _title(r["title"], r["first"])
                result.append({
                    "id": _key("T3", r["thread_id"]), "title": UNNAMED if quoted else title[:110],
                    "workspace": _workspace(r["workspace"]),
                    **({"time": local_time(r["updated_at"])} if with_time else {}),
                })
            return result
    except ERRORS:
        return []


def _catalogue(home):
    rows = {}
    issues = []
    scheduled, hosts = set(), set()
    if home.allows("codex"):
        for config in (home / ".codex/automations").glob("*/automation.toml"):
            try:
                identifier, text = _automation(home, config.parent.name)
                # The daily editor writes to the desk from a normal project thread.
                # Its heartbeat does not turn that thread into a report source.
                if re.search(r"(?:\./brain|start\.py) briefing (?:guide|save)\b", text):
                    hosts.add(identifier)
                    continue
                scheduled.add(identifier)
                # AI HOT delivers to a second thread after writing the daily Markdown.
                if config.parent.name == "ai-hot":
                    target = re.search(r"绑定线程\s+([a-f0-9-]+)", text)
                    if target and UUID.fullmatch(target[1]):
                        scheduled.add(target[1])
            except ERRORS:
                continue

    def add(kind, identifier, title, timestamp, backend, ref, workspace, first=""):
        key = _key(backend, identifier)
        title, quoted = _title(title, first)
        rows[key] = (
            {
                "id": key, "source": kind, "via": backend, "title": title, "quoted": quoted,
                "time": timestamp, "workspace": _workspace(workspace),
            }, ref,
        )

    if home.allows("codex"):
        try:
            with history_db(home) as history:
                available = {
                    r[0]
                    for r in history.execute("""
                    SELECT DISTINCT thread_id FROM thread_turns
                    WHERE status='completed' AND final_agent_item_id IS NOT NULL
                """)
                }
            with codex_db(home) as db:
                columns = {r[1] for r in db.execute("PRAGMA table_info(threads)")}
                cwd = "cwd" if "cwd" in columns else "''"
                first = "first_user_message" if "first_user_message" in columns else "NULL"
                for row in db.execute(f"""
                    SELECT id,coalesce(nullif(name,''),title) label,updated_at,{cwd} cwd,{first} initial FROM threads
                    WHERE archived=0 AND thread_source='user' AND agent_path IS NULL
                      AND source IN ('vscode','exec','cli') AND coalesce(originator,'') NOT IN ('codex_exec','T3 Code')
                """):
                    if row["id"] in scheduled or row["id"] not in available:
                        continue
                    try:
                        time = local_time(row["updated_at"])
                        if row["id"] in hosts:
                            # The daily run touches this thread. Show when it was last talked in.
                            time = next((t for t, body in codex_answers(home, row["id"]) if _body(body)), time)
                        add(
                            "codex",
                            row["id"],
                            row["label"],
                            time,
                            "Codex",
                            row["id"], row["cwd"], row["initial"],
                        )
                    except (OSError, sqlite3.Error):
                        issues.append("Codex")
                    except ERRORS:
                        continue
        except ERRORS:
            issues.append("Codex")

    # Claude Code's Mac app keeps display titles and archive flags in a separate index.
    metadata = {}
    if home.allows("claude"):
        folder = home / "Library/Application Support/Claude/claude-code-sessions"
        for path in folder.glob("*/*/local_*.json"):
            try:
                if readable(path, folder):
                    record = json.loads(path.read_bytes())
                    for identifier in [record["cliSessionId"], *(record.get("priorCliSessionIds") or [])]:
                        if isinstance(identifier, str):
                            metadata[identifier] = record
            except ERRORS:
                continue
    linked = set()
    if home.allows("t3"):
        try:
            with t3_db(home) as db:
                for row in _t3_threads(db, "completed"):
                    add(
                        {"codex": "codex", "antigravity": "gemini"}.get(row["default_provider"], "claude"),
                        row["thread_id"],
                        row["title"],
                        local_time(row["updated_at"]),
                        "T3",
                        row["thread_id"], row["workspace"], row["first"],
                    )
                linked = {
                    row[0]
                    for row in db.execute("""
                    SELECT json_extract(payload_json,'$.nativeThreadRef.nativeId')
                    FROM orchestration_v2_projection_provider_threads
                    WHERE provider='claudeAgent' AND thread_id NOT LIKE 'import:%'
                """)
                }
        except ERRORS:
            issues.append("T3")

    if home.allows("claude"):
        root = home / ".claude/projects"
        if not root.is_dir():
            issues.append("Claude Code")
        for path in root.glob("*/*.jsonl"):
            if not UUID.fullmatch(path.stem) or path.stem in linked or "--t3-scratch-" in path.parent.name:
                continue
            # Agents start sessions of their own in temporary folders. Nobody talked there.
            if re.match(r"-(?:private-)?(?:tmp|var)-", path.parent.name):
                continue
            record = metadata.get(path.stem, {})
            if record.get("isArchived") or (record and path.stem != record["cliSessionId"]):
                continue
            try:
                if readable(path, root):
                    info = path.stat()
                    custom, first, cwd = _claude_info(path, info.st_mtime_ns, info.st_size)
                    title = custom or record.get("title") or path.parent.name
                    add("claude", path.stem, title, local_time(info.st_mtime), "Claude Code", path, cwd, first)
            except OSError:
                # Skipping it quietly would count whatever was said there as read.
                issues.append("Claude Code")
            except ERRORS:
                continue
    for kind in EXPORTS:
        base = home.root / "answers" / kind
        if not base.is_dir() or base.resolve() != base:
            continue
        for path in base.glob("*.md"):
            if readable(path, base) and path.stat().st_size <= 4194304:
                stamp = local_time(path.stat().st_mtime)
                add(kind, kind + "/" + path.name, path.stem, stamp, "Markdown", path, "")
    counts = Counter((r["source"], r["title"]) for r, _ in rows.values())
    for key, (r, _) in list(rows.items()):
        if len(r["title"]) > 40 and counts[r["source"], r["title"]] >= 5:
            del rows[key]
        else:
            r["title"] = r["title"][:110]
    return rows, list(dict.fromkeys(issues))


def _t3_rows(db, threads):
    # Pick the last settled assistant message *before* searching for a term.
    return db.execute(
        """
        WITH replies AS (
            SELECT r.thread_id, r.completed_at, m.rowid message,
                row_number() OVER (PARTITION BY m.run_id ORDER BY m.created_at DESC,m.rowid DESC) n
            FROM orchestration_v2_projection_runs r JOIN orchestration_v2_projection_messages m
              ON m.run_id=r.run_id AND m.thread_id=r.thread_id
            WHERE r.thread_id IN (SELECT value FROM json_each(?))
              AND r.status='completed' AND r.completed_at IS NOT NULL
              AND m.role='assistant' AND m.streaming=0
        )
        SELECT r.thread_id, r.completed_at, json_extract(m.payload_json,'$.text') answer
        FROM replies r JOIN orchestration_v2_projection_messages m ON m.rowid=r.message
        WHERE n=1 ORDER BY r.completed_at DESC
        """, (json.dumps(threads),),
    )


def _t3_answers(home, thread):
    with t3_db(home) as db:
        for row in _t3_rows(db, [thread]):
            if isinstance(row["answer"], str):
                yield local_time(row["completed_at"]), row["answer"]


def _body(text):
    value = clean(text) if isinstance(text, str) else ""
    return "" if "<heartbeat>" in value else value


def _exported(path):
    """A conclusion the user saved by hand. The whole file is one answer."""
    yield local_time(path.stat().st_mtime), path.read_text(encoding="utf-8-sig")


def answers(home, info, ref):
    if info["via"] == "Markdown":
        messages = _exported(ref)
    elif info["via"] == "T3":
        messages = _t3_answers(home, ref)
    elif info["source"] == "claude":
        messages = claude_answers(ref)
    else:
        messages = codex_answers(home, ref)
    with closing(messages):
        for stamp, text in messages:
            value = _body(text)
            if value:
                yield {"time": stamp, "body": value}


def _public(info):
    return {k: v for k, v in info.items() if k not in ("workspace", "quoted")}


def shared(info):
    """The same entry for another AI, or for a page. The user's own words are not a title there,
    and neither is a password, an address or a number long enough to be a phone or a card."""
    title = UNNAMED if info["quoted"] else hide_codes(info["title"])
    title = re.sub(r"[\w.+-]+@[\w.-]+|wxid_[\w-]+|\d(?:[ -]?\d){7,}", "…", title)
    return {**_public(info), "title": title}


def conversations(home, identifier="", page=0, *, show=_public):
    if (identifier and not re.fullmatch("[a-f0-9]{24}", identifier)) or not 0 <= page <= 1000:
        raise ValueError("无效的对话位置。")
    rows, issues = _catalogue(home)
    if not identifier:
        return {
            "threads": sorted(
                (show(info) for info, _ in rows.values()), key=lambda r: r["time"], reverse=True
            ),
            "unavailable": issues,
        }
    if identifier not in rows:
        raise ValueError("此对话已不在本机可读列表中。")
    info, ref = rows[identifier]
    results = []
    try:
        with closing(answers(home, info, ref)) as messages:
            for index, result in enumerate(messages):
                if index < page * PAGE:
                    continue
                results.append(result)
                if len(results) > PAGE:
                    break
    except ERRORS:
        raise ValueError("未能读取这份本机对话，请刷新后重试。") from None
    return {"thread": show(info), "answers": results[:PAGE], "more": len(results) > PAGE, "page": page}


def _finals(home, rows):
    """Every final answer with the thread it belongs to, newest first within each thread."""
    for via, connect, query in (("Codex", history_db, _codex_rows), ("T3", t3_db, _t3_rows)):
        threads = {ref: info for info, ref in rows.values() if info["via"] == via}
        if not threads:
            continue
        try:
            with connect(home) as db:
                for row in query(db, list(threads)):
                    if row["thread_id"] in threads:
                        yield threads[row["thread_id"]], row["completed_at"], row["answer"]
        except ERRORS:
            continue
    for info, ref in rows.values():
        read = {"Claude Code": claude_answers, "Markdown": _exported}.get(info["via"])
        if read:
            try:
                for stamp, text in read(ref):
                    yield info, stamp, text
            except ERRORS:
                continue


def search_answers(home, query, limit=20, *, source="", show=_public, clean_up=None):
    """One hit per conversation, its closest answer. `page` and `at` say where that answer is."""
    words = wanted(query)
    rows = {k: row for k, row in _catalogue(home)[0].items() if source in ("", row[0]["source"])}
    hits, close, found = {}, {}, {}
    for info, _ in rows.values():
        entry = show(info)
        named = {w for w in words if w in entry["title"].casefold()}
        found[info["id"]] = named
        if named:
            hits[info["id"]] = {**entry, "snippet": entry["title"]}
    count = Counter()
    for info, stamp, text in _finals(home, rows):
        body = _body(text)
        if not body:
            continue
        key = info["id"]
        place = count[key]
        count[key] += 1
        # Clean the whole answer first. A cut through a link or a code would hide what it was, and
        # whatever is hidden must not decide which conversations come back either.
        body = clean_up(body) if clean_up else body
        folded = body.casefold()
        here = [w for w in words if w in folded]
        found[key].update(here)
        # Answers come newest first. An older one is only shown if it has more of the words.
        if len(here) <= close.get(key, 0):
            continue
        close[key] = len(here)
        term = min(here, key=folded.find)
        at = folded.find(term)
        hits[key] = {
            **show(info), "time": local_time(stamp),
            "snippet": " ".join(body[max(0, at - 48):at + len(term) + 72].split()),
            "page": place // PAGE, "at": place % PAGE, "term": term,
        }
    for key, hit in hits.items():
        hit["missing"] = [w for w in words if w not in found[key]]
    newest = sorted(hits.values(), key=lambda hit: hit["time"], reverse=True)
    return best(newest, words)[:limit]
