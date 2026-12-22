"""Onboard one explicit resource at a time. Never enumerate the import's parent."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import local_answers
import workspace
import yaml
from desk import EditConflict, install_file, safe_child
from morning import SOURCES, TASKS, Morning, parse_day

MAX_FILE = 4 * 1024 * 1024


def status(library, day, dialogs=False):
    """Use the same readers as the homepage but never print titles or bodies."""
    feed = Morning(library)
    issue = feed.edition(day)
    fields = ("state", "via", "active", "previous", "message")
    result = {
        "day": day,
        "demo": workspace.DEMO,
        "reports": {
            row["key"]: {k: row[k] for k in fields if k in row and row[k] != ""}
            for row in issue["rows"]
        },
        "configured": {
            "wechat_daily": bool(feed.options.get("wechat_daily")),
            "codex_tasks": sorted(feed.options.get("codex_tasks", {})),
            "dialogs": feed.options.get("dialogs", []),
        },
    }
    if dialogs:
        listing = local_answers.conversations(
            feed.home, root=feed.root, providers=feed.options.get("dialogs", [])
        )
        result["dialogs"] = {
            "by_source": Counter(t["source"] for t in listing["threads"]),
            "by_reader": Counter(t["via"] for t in listing["threads"]),
            "unavailable": listing["unavailable"],
        }
    return result


READERS = ("codex", "claude", "t3")


def configure(root, key, value=None, *, remove=False):
    """Change a single mapping without replacing unrelated settings."""
    path = safe_child(root, "sources.json")
    original = path.read_bytes() if path.is_file() else None
    config = workspace.options(root)
    before = json.dumps(config, sort_keys=True)
    if key in READERS:
        if value is not None:
            raise ValueError("本机对话来源不接受路径或任务编号。")
        enabled = config.get("dialogs", [])
        if remove and key in enabled:
            config["dialogs"] = [item for item in enabled if item != key]
        elif not remove and key not in enabled:
            config["dialogs"] = [*enabled, key]
    elif key in TASKS or key == "wechat":
        group, name = (
            (config, "wechat_daily") if key == "wechat" else (config.get("codex_tasks", {}), key)
        )
        if remove:
            group.pop(name, None)
        else:
            if not value:
                raise ValueError("请指定晨报目录或所选 Codex 任务的目录名。")
            if key == "wechat":
                folder = Path(value).expanduser()
                if not folder.is_absolute() or not folder.is_dir():
                    raise ValueError("请指定微信晨报文件夹的绝对路径。")
                value = str(folder.resolve())
            else:
                if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
                    raise ValueError("任务名应为单个目录名。")
                try:
                    local_answers.profile(Path.home(), value)
                except local_answers.ERRORS:
                    raise ValueError(
                        "任务不可读或没有绑定本机对话，请改用 Markdown 输出。"
                    ) from None
                config["codex_tasks"] = group
            if name in group and group[name] != value:
                raise ValueError("已有不同来源，保留原设置。需要替换时先断开该项。")
            group[name] = value
    else:
        raise ValueError("未知来源。")
    if json.dumps(config, sort_keys=True) == before:
        return {"key": key, "state": "unchanged"}
    payload = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode()
    try:
        install_file(path, payload, expected=original)
    except EditConflict:
        raise ValueError("来源设置已更改，请核对后重试。") from None
    return {"key": key, "state": "disconnected" if remove else "configured"}


def _write(path, data):
    if len(data) > MAX_FILE:
        raise ValueError("单份资料不能超过 4 MiB。")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    existed = path.exists()
    install_file(path, data)
    return "existing" if existed else "added"


def _report(root, day, key):
    return safe_child(root, "reports", day, key + ".md")


def daily(root, day):
    # Keep a person's own edition, including the wiki fallback, visible.
    path = _report(root, day, "ai")
    wiki = safe_child(root, "wiki", "derived", f"daily-brief-{day}.md")
    if path.exists() or wiki.exists():
        return {"day": day, "state": "existing", "key": "ai"}
    import aihot_daily

    data = aihot_daily.fetch(day)
    if data is None:
        return {"day": day, "state": "not_published", "key": "ai"}
    body, count = aihot_daily.render(data, day)
    return {"day": day, "state": _write(path, body.encode()), "key": "ai", "items": count}


def _note(root, path, data, text, visibility, day):
    # The original stays byte-for-byte in raw. Do not execute or inherit foreign metadata.
    head = re.match(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", text, re.DOTALL)
    if head:
        if visibility == "local" and re.search(r"(?i)\b(private|diary)\b", head[1]):
            raise ValueError("原笔记带私人标识，请用默认的 private 模式导入。")
        text = text[head.end() :].strip()
    if not text:
        raise ValueError("笔记正文为空。")
    slug = "import-" + hashlib.sha256(data).hexdigest()[:20]
    raw = safe_child(root, "raw", "imports", slug + ".md")
    page = safe_child(root, "wiki", "sources", slug + ".md")
    rel = raw.relative_to(root).as_posix()
    meta = {
        "title": " ".join(path.stem.split()),
        "status": "active",
        "updated": day,
        "visibility": visibility,
        "source_type": "markdown",
        "sources": [rel],
        "raw_path": rel,
    }
    header = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
    payload = f"---\n{header}---\n\n{text}\n".encode()
    if page.exists():
        # The user may have edited the page or restricted its visibility since import.
        if not raw.is_file() or raw.read_bytes() != data or not page.is_file():
            raise ValueError("同名来源或原件不一致，请先核对。")
        existing = page.read_text(encoding="utf-8-sig").partition("\n---\n")[0]
        try:
            current = yaml.safe_load(existing)
        except yaml.YAMLError:
            current = None
        if not isinstance(current, dict) or current.get("visibility") != visibility:
            raise ValueError("已有来源页的可见性不同或无法核实，未覆盖。")
        state = "existing"
    else:
        if len(payload) > MAX_FILE:
            raise ValueError("笔记过大，请选取较短的 Markdown。")
        _write(raw, data)
        state = _write(page, payload)
    return {"state": state, "page": page.relative_to(root).as_posix()}


def add(root, kind, path, day, visibility=None):
    if path.is_symlink() or not path.is_file() or path.suffix.lower() != ".md":
        raise ValueError("请指定单个 Markdown 文件，不接受目录或符号链接。")
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError("单份资料不能超过 4 MiB。")
    text = data.decode("utf-8-sig").strip()
    if not text or "\x00" in text:
        raise ValueError("请选择非空的 UTF-8 Markdown 文本。")
    if kind == "note":
        return _note(root, path, data, text, visibility or "private", day)
    if kind in SOURCES:
        return {"key": kind, "day": day, "state": _write(_report(root, day, kind), data)}
    if kind in local_answers.EXPORTS:
        dest = safe_child(root, "answers", kind, path.stem + ".md")
        return {"key": kind, "state": _write(dest, data)}
    raise ValueError("未知来源类型。")


def command(root, library, args):
    parser = argparse.ArgumentParser(prog="./brain sources")
    commands = parser.add_subparsers(dest="action", required=True)
    view = commands.add_parser("status", help="查看各栏目状态，不输出正文或对话标题")
    view.add_argument("--dialogs", action="store_true", help="额外检查已选的本机对话目录")
    targets = ["wechat", *sorted(TASKS), *READERS]
    link = commands.add_parser("link", help="关联指定的晨报目录、定时任务或本机对话来源")
    link.add_argument("target", choices=targets)
    link.add_argument("value", nargs="?", help="微信晨报绝对目录或本机 Codex 任务名")
    unlink = commands.add_parser("unlink", help="只断开指定来源，保留本机文件")
    unlink.add_argument("target", choices=targets)
    hot = commands.add_parser("aihot", help="读取指定日期的 AIHOT 日报到每日阅读")
    put = commands.add_parser("add", help="导入选定的一份 UTF-8 Markdown")
    put.add_argument("kind", choices=[*SOURCES, *local_answers.EXPORTS, "note"])
    put.add_argument("path", type=Path)
    put.add_argument("--visibility", choices=["local", "private"], help="笔记默认 private")
    for sub in (view, hot, put):
        sub.add_argument("--day", help="报告日期 YYYY-MM-DD，默认北京时间今天")
    opt = parser.parse_args(args)
    today = dt.datetime.now(local_answers.LOCAL).date().isoformat()
    day = getattr(opt, "day", None)
    if day is None:
        day = today
    if parse_day(day).year < 2000 or day > today:
        raise ValueError("请选择 2000 年至今天的报告日期。")
    if opt.action == "status":
        result = status(library, day, opt.dialogs)
    elif workspace.DEMO:
        raise ValueError("演示模式不接入真实来源，请使用个人库。")
    elif opt.action == "link":
        result = configure(root, opt.target, opt.value)
    elif opt.action == "unlink":
        result = configure(root, opt.target, remove=True)
    elif opt.action == "aihot":
        result = daily(root, day)
    else:
        if opt.kind not in SOURCES and opt.day is not None:
            parser.error("--day 只用于日报和周报。")
        if opt.kind != "note" and opt.visibility is not None:
            parser.error("--visibility 只用于笔记。")
        result = add(root, opt.kind, opt.path.expanduser(), day, opt.visibility)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
