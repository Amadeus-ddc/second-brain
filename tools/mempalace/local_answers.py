"""Read completed answers only. A catalogue lookup never reads a transcript body."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sqlite3
from contextlib import closing

LOCAL = dt.timezone(dt.timedelta(hours=8))
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
PAGE = 12
EXPORTS = ("codex", "claude", "other")
ERRORS = (OSError, ValueError, sqlite3.Error, KeyError, TypeError, AttributeError, OverflowError)


def local_time(value):
    if isinstance(value, (float, int)):
        date = dt.datetime.fromtimestamp(value, LOCAL)
    else:
        date = dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(LOCAL)
    return date.isoformat(timespec="seconds")


def readable(path, folder):
    return (
        path.is_absolute()
        and path.is_relative_to(folder)
        and path.resolve() == path
        and path.is_file()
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


def codex_answers(home, identifier):
    """The final-item pointer also works for conversations whose raw files are compressed."""
    with history_db(home) as db:
        for row in db.execute(
            """
            SELECT t.completed_at, json_extract(i.item_json,'$.text') answer
            FROM thread_turns t JOIN thread_items i
              ON i.thread_id=t.thread_id AND i.turn_id=t.turn_id AND i.item_id=t.final_agent_item_id
            WHERE t.thread_id=? AND t.status='completed' AND t.completed_at IS NOT NULL
              AND i.item_type='agentMessage' AND coalesce(json_extract(i.item_json,'$.phase'),'final_answer')='final_answer'
            ORDER BY t.completed_at DESC,t.rollout_ordinal DESC
        """,
            (identifier,),
        ):
            if isinstance(row["answer"], str) and row["answer"].strip():
                yield local_time(row["completed_at"]), row["answer"]


def clean(text):
    # Model-specific footer and UI directives have no meaning in this reader.
    text = re.sub(r"<oai-mem-citation>[\s\S]*?(?:</oai-mem-citation>|$)", "", text)
    text = re.sub(r"(?m)^:::[a-z]+\{[^\n]*\}\s*$|^:::\s*$|^::[a-z][-a-z]*\{[^\n]*\}\s*$", "", text)
    return re.sub(r"[^\n]*", "", text).strip()


def claude_answers(path):
    """Only terminal text blocks in the selected main conversation, never thinking or tool results."""
    answers = []
    with path.open("rb") as stream:
        for line in stream:
            if b'"end_turn"' not in line:
                continue
            try:
                event = json.loads(line)
                msg = event.get("message") or {}
                if (
                    event.get("type") != "assistant"
                    or event.get("isSidechain")
                    or msg.get("role") != "assistant"
                    or msg.get("stop_reason") != "end_turn"
                    or msg.get("model") == "<synthetic>"
                ):
                    continue
                value = "\n\n".join(
                    item["text"] for item in msg["content"] if item["type"] == "text"
                )
                if value.strip():
                    answers.append((local_time(event["timestamp"]), value))
            except ERRORS:
                continue
    yield from reversed(answers)


def _catalogue(home, root, providers):
    rows = {}
    issues = []
    if "codex" in providers:
        scheduled = set()
        for config in (home / ".codex/automations").glob("*/automation.toml"):
            try:
                identifier, text = _automation(home, config.parent.name)
                # The daily editor writes to the desk from a normal project thread.
                # Its heartbeat does not turn that thread into a report source.
                if "./brain briefing save" in text and "./brain briefing status" in text:
                    continue
                scheduled.add(identifier)
                # AI HOT delivers to a second thread after writing the daily Markdown.
                if config.parent.name == "ai-hot":
                    target = re.search(r"绑定线程\s+([a-f0-9-]+)", text)
                    if target and UUID.fullmatch(target[1]):
                        scheduled.add(target[1])
            except ERRORS:
                continue

    def add(kind, identifier, title, timestamp, backend, ref):
        key = hashlib.sha256(f"{backend}:{identifier}".encode()).hexdigest()[:24]
        title = " ".join((title or "").split())
        if title.startswith(("# AGENTS.md", "<", "Automation:", "# Applications mentioned")):
            title = ""
        rows[key] = (
            {
                "id": key,
                "source": kind,
                "via": backend,
                "title": title[:110] or "未命名对话",
                "time": timestamp,
            },
            ref,
        )

    if "codex" in providers:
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
                for row in db.execute("""
                    SELECT id,coalesce(nullif(name,''),title) label,updated_at FROM threads
                    WHERE archived=0 AND thread_source='user' AND agent_path IS NULL
                      AND source IN ('vscode','exec','cli') AND coalesce(originator,'') NOT IN ('codex_exec','T3 Code')
                """):
                    if row["id"] in scheduled or row["id"] not in available:
                        continue
                    try:
                        add(
                            "codex",
                            row["id"],
                            row["label"],
                            local_time(row["updated_at"]),
                            "Codex",
                            row["id"],
                        )
                    except ERRORS:
                        continue
        except ERRORS:
            issues.append("Codex")

    # Claude Code's Mac app keeps display titles and archive flags in a separate index.
    metadata = {}
    if "claude" in providers:
        folder = home / "Library/Application Support/Claude/claude-code-sessions"
        for path in folder.glob("*/*/local_*.json"):
            try:
                if readable(path, folder):
                    record = json.loads(path.read_bytes())
                    for identifier in [
                        record["cliSessionId"],
                        *(record.get("priorCliSessionIds") or []),
                    ]:
                        if isinstance(identifier, str):
                            metadata[identifier] = record
            except ERRORS:
                continue
    linked = set()
    if "t3" in providers:
        try:
            with t3_db(home) as db:
                # Exclude scheduled runs, imported duplicates, tools and delegated jobs.
                for row in db.execute("""
                    SELECT t.thread_id,t.default_provider,t.title,t.updated_at FROM orchestration_v2_projection_threads t
                    WHERE t.deleted_at IS NULL AND t.archived_at IS NULL AND t.default_provider IN ('codex','claudeAgent')
                      AND t.thread_id NOT LIKE 'import:%' AND t.thread_id NOT LIKE 'mcp:%'
                      AND t.thread_id NOT LIKE 'thread:dele%' AND t.thread_id NOT LIKE 'thread:subagent:%'
                      AND NOT EXISTS (SELECT 1 FROM scheduled_tasks s WHERE s.thread_id=t.thread_id)
                      AND EXISTS (SELECT 1 FROM orchestration_v2_projection_runs r
                           WHERE r.thread_id=t.thread_id AND r.status='completed')
                """):
                    kind = "codex" if row["default_provider"] == "codex" else "claude"
                    add(
                        kind,
                        row["thread_id"],
                        row["title"],
                        local_time(row["updated_at"]),
                        "T3",
                        row["thread_id"],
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

    if "claude" in providers:
        projects = home / ".claude/projects"
        if not projects.is_dir():
            issues.append("Claude Code")
        for path in projects.glob("*/*.jsonl"):
            if (
                not UUID.fullmatch(path.stem)
                or path.stem in linked
                or "--t3-scratch-" in path.parent.name
            ):
                continue
            record = metadata.get(path.stem, {})
            if record.get("isArchived") or (record and path.stem != record["cliSessionId"]):
                continue
            try:
                if readable(path, projects):
                    title = record.get("title") or path.parent.name.rsplit("-Documents-", 1)[-1]
                    add(
                        "claude",
                        path.stem,
                        title,
                        local_time(path.stat().st_mtime),
                        "Claude Code",
                        path,
                    )
            except ERRORS:
                continue
    for kind in EXPORTS:
        base = root / "answers" / kind
        if not base.is_dir() or base.resolve() != base:
            continue
        for path in base.glob("*.md"):
            if readable(path, base) and path.stat().st_size <= 4194304:
                add(
                    kind,
                    kind + "/" + path.name,
                    path.stem,
                    local_time(path.stat().st_mtime),
                    "Markdown",
                    path,
                )
    return rows, issues


def _t3_answers(home, thread):
    # A run can contain progress messages. Only take its last settled assistant message.
    with t3_db(home) as db:
        for row in db.execute(
            """
            WITH replies AS (
                SELECT r.completed_at, m.payload_json,
                    row_number() OVER (PARTITION BY m.run_id ORDER BY m.created_at DESC,m.rowid DESC) n
                FROM orchestration_v2_projection_runs r JOIN orchestration_v2_projection_messages m
                  ON m.run_id=r.run_id AND m.thread_id=r.thread_id
                WHERE r.thread_id=? AND r.status='completed' AND r.completed_at IS NOT NULL
                  AND m.role='assistant' AND m.streaming=0
            )
            SELECT completed_at, json_extract(payload_json,'$.text') body FROM replies
            WHERE n=1 ORDER BY completed_at DESC
        """,
            (thread,),
        ):
            if isinstance(row["body"], str):
                yield local_time(row["completed_at"]), row["body"]


def conversations(home, identifier="", page=0, *, root, providers=()):
    if (identifier and not re.fullmatch("[a-f0-9]{24}", identifier)) or not 0 <= page <= 1000:
        raise ValueError("无效的对话位置。")
    rows, issues = _catalogue(home, root, providers)
    if not identifier:
        return {
            "threads": sorted(
                (info for info, _ in rows.values()), key=lambda r: r["time"], reverse=True
            ),
            "unavailable": issues,
        }
    if identifier not in rows:
        raise ValueError("此对话已不在本机可读列表中。")
    info, ref = rows[identifier]
    results = []
    try:
        if info["via"] == "Markdown":
            if not readable(ref, root / "answers"):
                raise ValueError
            body = ref.read_text(encoding="utf-8-sig").strip()
            return {
                "thread": info,
                "answers": [{"time": info["time"], "body": body}] if body and not page else [],
                "page": page,
                "more": False,
            }
        if info["via"] == "T3":
            messages = _t3_answers(home, ref)
        else:
            messages = (
                claude_answers(ref) if info["source"] == "claude" else codex_answers(home, ref)
            )
        with closing(messages):
            skip = page * PAGE
            for stamp, text in messages:
                value = clean(text)
                if not value or "<heartbeat>" in value:
                    continue
                if skip:
                    skip -= 1
                    continue
                results.append({"time": stamp, "body": value})
                if len(results) > PAGE:
                    break
    except ERRORS:
        raise ValueError("未能读取这份本机对话，请刷新后重试。") from None
    return {"thread": info, "answers": results[:PAGE], "more": len(results) > PAGE, "page": page}
