"""Local reading state and version-checked edits to registered inbox drafts."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import tempfile
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path

import catalog
import yaml

DEFAULTS = {
    "theme": "auto",
    "size": 18,
    "font": "serif",
    "history": True,
    "following": [],
    "startInbox": True,
}
CHOICES = {
    "theme": ("auto", "paper", "night"),
    "size": (16, 17, 18, 19, 20, 21, 22),
    "font": ("serif", "sans"),
    "history": (True, False),
    "startInbox": (True, False),
}
KINDS = ("想法", "问题", "摘录", "待办", "修正")
BODY_MARK = "<!-- desk:body -->"
CONFLICT = "这条手记已被修改或移动，未覆盖原稿。请复制当前文字，刷新后再核对。"
SCHEMA = """
CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS saved (page TEXT PRIMARY KEY, saved TEXT NOT NULL, due TEXT);
CREATE TABLE IF NOT EXISTS reading (
    page TEXT PRIMARY KEY, touched TEXT NOT NULL, anchor TEXT, label TEXT, offset REAL, progress REAL);
CREATE TABLE IF NOT EXISTS captures (
    id TEXT PRIMARY KEY, created TEXT NOT NULL, digest TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
"""


class EditConflict(ValueError):
    """The file is no longer the editable version seen by this window."""


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def text(value, maximum, *, optional=False):
    if not isinstance(value, str) or "\x00" in value or len(value) > maximum:
        raise ValueError(f"文字长度应在 {maximum} 字以内。")
    value = value.strip()
    if not optional and not value:
        raise ValueError("请填写内容。")
    return value


def flag(value):
    if type(value) is not bool:
        raise ValueError("需指定操作状态。")
    return value


def fraction(value):
    if type(value) not in (int, float) or not 0 <= value <= 1 or not math.isfinite(value):
        raise ValueError("无效的阅读进度。")
    return round(value, 5)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("手记编号无效。")
    return value


def anchor(value):
    if not isinstance(value, str) or not re.fullmatch("[a-zA-Z0-9_-]{0,64}", value):
        raise ValueError("段落编号无效。")
    return value


def safe_child(base, *names):
    """Only stat fixed subdirectories and regular files, never follow user-created links."""
    node = base
    for name in names:
        node = node / name
        if node.is_symlink():
            raise ValueError("书桌数据目录包含符号链接，未读写此路径。")
    return node


def plain(value):
    # Whitespace and Markdown block delimiters can differ in a browser selection.
    return re.sub(r"[\s·|>*#\x60]+", "", value)


def excerpt_in(page, quote):
    cleaned = plain(quote)
    body = re.sub(r"<!--[\s\S]*?-->", "", page["body"])
    if not cleaned or "〔私人资料〕" in quote:
        return False
    if cleaned in plain(catalog.clean(body)):
        return True
    # Native text selection may omit list markers and read-only checkboxes.
    stripped = re.sub(r"(?m)^[ \t]*(?:\d+\. |[-*] \[[ xX]\] )", "", body)
    return cleaned in plain(catalog.clean(stripped))


def parse_file(path, version):
    """The version in the cache key changes on edits and atomic replacements."""
    raw = path.read_bytes()
    content = raw.decode("utf-8").replace("\r\n", "\n")
    header, sep, body = content.removeprefix("---\n").partition("\n---\n")
    if not (sep and content.startswith("---\n")):
        return None, "", None
    data = yaml.load(header, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    # Keep edits made in Obsidian. Only omit generated context at the top.
    prefix, mark, note = body.partition("\n" + BODY_MARK + "\n")
    revision = hashlib.sha256(raw).hexdigest() if mark else None
    return data, (note if mark else prefix).strip(), revision


def install_file(path, payload, *, expected=None):
    """Publish fully written bytes. Creates are exclusive. Edits require the original bytes."""
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".desk-", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        if expected is not None:
            if (
                path.is_symlink()
                or not path.is_file()
                or path.stat().st_nlink != 1
                or path.stat().st_size != len(expected)
                or path.read_bytes() != expected
            ):
                raise EditConflict(CONFLICT)
            os.replace(temporary, path)
            return
        try:
            os.link(temporary, path)
        except FileExistsError:
            # A crash between link() and COMMIT leaves an already published draft.
            if (
                path.is_symlink()
                or not path.is_file()
                or path.stat().st_size != len(payload)
                or path.read_bytes() != payload
            ):
                raise ValueError("已有同名文件，保留原文件。") from None
    finally:
        Path(temporary).unlink(missing_ok=True)


class Desk:
    """One profile per visibility mode. The index, the user's state and the intake are independent."""

    def __init__(self, library, root, *, read_only=False):
        self.library = library
        self.root = Path(root).resolve()
        self.profile = "private" if library.private else "local"
        self.read_only = read_only
        # One cache per server. ACLs and completion state are checked on every read.
        self._parse = lru_cache(maxsize=4096)(parse_file)

    @contextmanager
    def connection(self, *, write=False):
        directory = safe_child(self.root, ".second-brain")
        path = safe_child(directory, f"desk-{self.profile}.sqlite3")
        if write:
            if self.read_only:
                raise ValueError("当前窗口为只读模式。")
            directory.mkdir(mode=0o700, exist_ok=True)
            try:
                os.close(os.open(path, os.O_EXCL | os.O_WRONLY | os.O_CREAT, 0o600))
            except FileExistsError:
                pass
        elif not path.exists():
            yield None
            return
        mode = "rw" if write else "ro"
        with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            if write:
                if not db.execute("PRAGMA user_version").fetchone()[0]:
                    db.executescript("BEGIN IMMEDIATE;" + SCHEMA + "PRAGMA user_version=1; COMMIT;")
                db.execute("BEGIN IMMEDIATE")
            elif not db.execute("PRAGMA user_version").fetchone()[0]:
                yield None
                return
            with db:
                yield db

    def file(self, uid):
        return safe_child(self.root, "inbox", "markdown", f"desk-{self.profile}-{identifier(uid)}.md")

    def visible(self, page):
        path = text(page, 600)
        with self.library.connection() as db:
            if not db.execute(
                "SELECT 1 FROM pages WHERE path=? AND private<=? AND role NOT IN ('navigation','events')",
                (path, int(self.library.private)),
            ).fetchone():
                raise ValueError("这篇内容不在当前书桌中。")
        return path

    def settings(self, db):
        return {
            **DEFAULTS,
            **{k: json.loads(v) for k, v in db.execute("SELECT key,value FROM preferences")},
        }

    def following(self):
        with self.connection() as db:
            return self.settings(db)["following"] if db is not None else []

    def follow(self, db, data):
        # Read-modify-write in the same transaction so another window's terms are preserved.
        value = text(data.get("term"), 36)
        if not any(ch.isalnum() for ch in value) or not value.isprintable():
            raise ValueError("请填入包含文字或数字的关键词。")
        value = " ".join(value.split())
        terms = self.settings(db)["following"]
        key = catalog.normalize(value)
        remaining = [t for t in terms if catalog.normalize(t) != key]
        if flag(data.get("enabled")):
            if len(remaining) != len(terms):
                return {"duplicate": True}
            if len(terms) >= 8:
                raise ValueError("最多关注 8 个关键词，可先取消一个。")
            remaining.append(value)
        db.execute("INSERT OR REPLACE INTO preferences VALUES ('following', ?)", (json.dumps(remaining),))
        return {"ok": True}

    def visible_paths(self):
        with self.library.connection() as index:
            return {
                p[0]
                for p in index.execute(
                    "SELECT path FROM pages WHERE private<=? AND role NOT IN ('navigation','events')",
                    (int(self.library.private),),
                )
            }

    def note(self, row, allowed):
        path = self.file(row["id"])
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 128 * 1024:
            return None
        data, body, revision = self._parse(
            path, (info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size)
        )
        if (
            not isinstance(data, dict)
            or data.get("desk_id") != row["id"]
            or data.get("visibility") != self.profile
        ):
            return None
        source = data.get("source", "")
        kind = data.get("kind")
        if not isinstance(source, str) or (source and source not in allowed) or kind not in KINDS:
            return None
        if kind == "待办":
            body = re.sub(r"^- \[[ xX]\] ", "", body, count=1)
        editable = (
            data.get("type") == "desk-note"
            and data.get("status") == "draft"
            and len(body) <= 6000
            and info.st_nlink == 1
        )
        return {
            "id": row["id"],
            "revision": revision if editable and not self.read_only else None,
            "created": row["created"],
            "kind": kind,
            "text": body,
            "done": bool(row["done"]),
            "source": source,
            "quote": str(data.get("quote", "")),
            "project": str(data.get("project", "")),
            "anchor": anchor(data.get("anchor", "")),
            "path": path.relative_to(self.root).as_posix(),
        }

    def snapshot(self):
        result = {
            "preferences": DEFAULTS,
            "saved": [],
            "history": [],
            "notes": [],
            "unavailable": 0,
            "readOnly": self.read_only,
        }
        with self.connection() as db:
            if db is None:
                return result
            allowed = self.visible_paths()
            result["preferences"] = self.settings(db)
            for field, table, sort in (("saved", "saved", "saved"), ("history", "reading", "touched")):
                result[field] = [
                    dict(row)
                    for row in db.execute(f"SELECT * FROM {table} ORDER BY {sort} DESC,rowid DESC")
                    if row["page"] in allowed
                ]
            for row in db.execute("SELECT * FROM captures ORDER BY created DESC,rowid DESC"):
                try:
                    item = self.note(row, allowed)
                except (ValueError, TypeError, OSError, yaml.YAMLError, RecursionError):
                    item = None
                if item:
                    result["notes"].append(item)
                else:
                    result["unavailable"] += 1
        return result

    def update(self, command, data):
        if not isinstance(data, dict):
            raise ValueError("需要 JSON 对象。")
        get = data.get
        if command not in {
            "settings",
            "follow",
            "bookmark",
            "position",
            "clear-history",
            "capture",
            "edit",
            "done",
        }:
            raise KeyError(command)
        with self.connection(write=True) as db:
            if command == "position":
                path = self.visible(get("page"))
                progress = fraction(get("progress"))
                reviewed = False
                if flag(get("finish", False)):
                    if progress != 1:
                        raise ValueError("读完后才能完成本次重读。")
                    # Scrolling to the bottom is not a review. Only an explicit
                    # confirmation can clear a reminder that is already due.
                    reviewed = bool(
                        db.execute(
                            "UPDATE saved SET due=NULL WHERE page=? AND due<=?",
                            (path, dt.date.today().isoformat()),
                        ).rowcount
                    )
                if not self.settings(db)["history"]:
                    return {"stored": False, "reviewed": reviewed}
                touched = now()
                db.execute(
                    "INSERT OR REPLACE INTO reading VALUES (?,?,?,?,?,?)",
                    (
                        path,
                        touched,
                        anchor(get("anchor", "")),
                        text(get("label", ""), 180, optional=True),
                        fraction(get("offset", 0)),
                        progress,
                    ),
                )
                return {"stored": True, "reviewed": reviewed, "touched": touched}
            if command == "follow":
                return self.follow(db, data)
            if command == "clear-history":
                if not flag(get("confirmed")):
                    raise ValueError("请确认清除阅读记录。")
                db.execute("DELETE FROM reading")
            elif command == "settings":
                for k, v in data.items():
                    if k not in CHOICES or type(v) is not type(DEFAULTS[k]) or v not in CHOICES[k]:
                        raise ValueError("请检查偏好设置。")
                    db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)", (k, json.dumps(v)))
            elif command == "bookmark":
                path = self.visible(get("page"))
                if flag(get("saved")):
                    due = catalog.valid_date(get("due")) if get("due") else None
                    db.execute(
                        "INSERT INTO saved VALUES (?,?,?) ON CONFLICT(page) DO UPDATE SET due=excluded.due",
                        (path, now(), due),
                    )
                else:
                    db.execute("DELETE FROM saved WHERE page=?", (path,))
            elif command == "capture":
                return self.capture(db, data)
            elif command == "edit":
                return self.edit(db, data)
            elif command == "done":
                if not db.execute(
                    "UPDATE captures SET done=? WHERE id=?",
                    (int(flag(get("done"))), identifier(get("id"))),
                ).rowcount:
                    raise ValueError("找不到这条手记。")
        return {"ok": True}

    def edit(self, db, data):
        """Only the user-authored text may change. Keep the source, quote and front matter verbatim."""
        uid = identifier(data.get("id"))
        version = data.get("revision")
        if not isinstance(version, str) or not re.fullmatch(r"[0-9a-f]{64}", version):
            raise ValueError("请先打开当前版本的手记。")
        row = db.execute("SELECT * FROM captures WHERE id=?", (uid,)).fetchone()
        path = self.file(uid)
        if row is None or not path.is_file():
            raise EditConflict(CONFLICT)
        try:
            item = self.note(row, self.visible_paths())
        except (ValueError, TypeError, OSError, yaml.YAMLError, RecursionError):
            item = None
        if not item or not item["revision"]:
            raise EditConflict(CONFLICT)
        body = text(data.get("text"), 6000, optional=item["kind"] == "摘录" and bool(item["quote"]))
        archive = safe_child(self.root, ".second-brain", "revisions", self.profile, uid)
        backup = safe_child(archive, version + ".md")
        if item["revision"] != version:
            if item["text"] == body and backup.is_file():
                return {"id": uid, "revision": item["revision"], "duplicate": True}
            raise EditConflict(CONFLICT)
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != version:
            raise EditConflict(CONFLICT)
        mark = b"\r\n" if raw.startswith(b"---\r\n") else b"\n"
        header, separator, content = raw.partition(mark + b"---" + mark)
        prefix, boundary, previous = content.partition(mark + BODY_MARK.encode() + mark)
        if not separator or not boundary:
            raise EditConflict(CONFLICT)
        if item["kind"] == "待办":
            checkbox = re.match(rb"^- \[[ xX]\] ", previous.lstrip())
            body = (checkbox[0].decode() if checkbox else "- [ ] ") + body
        payload = (
            header
            + separator
            + prefix
            + boundary
            + mark
            + body.replace("\r\n", "\n").encode().replace(b"\n", mark)
            + mark
        )
        if len(payload) > 128 * 1024:
            raise ValueError("文件过长，请在原编辑器中处理。")
        archive.mkdir(mode=0o700, parents=True, exist_ok=True)
        install_file(backup, raw)
        install_file(path, payload, expected=raw)
        return {"id": uid, "revision": hashlib.sha256(payload).hexdigest(), "duplicate": False}

    def capture(self, db, data):
        uid = identifier(data.get("id"))
        kind = data.get("kind")
        if kind not in KINDS:
            raise ValueError("请选择手记类型。")
        body = text(data.get("text", ""), 6000, optional=True)
        quote = text(data.get("quote", ""), 1200, optional=True)
        source = text(data.get("source", ""), 600, optional=True)
        project = text(data.get("project", ""), 100, optional=True)
        block = anchor(data.get("anchor", ""))
        if not body and not (kind == "摘录" and quote):
            raise ValueError("请写下一句话。")
        if quote and not source:
            raise ValueError("摘录需要保留来源。")
        parts = [self.profile, kind, body, quote, source, project, block]
        digest = hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()
        path = self.file(uid)
        row = db.execute("SELECT * FROM captures WHERE id=?", (uid,)).fetchone()
        if row:
            if row["digest"] != digest or not path.is_file():
                raise ValueError("请核对收件箱中的原手记，再保存为新手记。")
            return {"id": uid, "duplicate": True}
        if project and not any(p["project"] == project for p in self.library.home()["projects"]):
            raise ValueError("请选择可见的项目。")
        created = now()
        if path.exists():
            if not path.is_file() or path.stat().st_size > 128 * 1024:
                raise ValueError("已有同名文件，保留原文件。")
            # On a retry following a crash, the complete existing file must match byte for byte.
            match = re.search(rb"(?m)^created: '([0-9T.:\-+]+)'$", path.read_bytes())
            if match:
                created = match[1].decode()
        head = {
            "type": "desk-note",
            "desk_id": uid,
            "status": "draft",
            "visibility": self.profile,
            "created": created,
            "kind": kind,
        }
        context = []
        if project:
            head["project"] = project
        if source:
            item = self.library.read(self.visible(source), for_web=True)
            head["source"] = source
            head["sources"] = [source]
            if block:
                head["anchor"] = block
            context.append(f"来自 [[{source.removesuffix('.md')}|{item['title']}]]")
            if quote:
                if not excerpt_in(item, quote):
                    raise ValueError("摘录与当前正文无法对应。请重新选择一段原文，或去掉摘录只保存想法。")
                head["quote"] = quote
                head["excerpt_from_sha256"] = hashlib.sha256(item["body"].encode()).hexdigest()
                context.append("> " + quote.replace("\n", "\n> "))
        title = "# " + kind + " · " + created[:16].replace("T", " ")
        if kind == "待办":
            body = "- [ ] " + body
        front = yaml.safe_dump(head, allow_unicode=True, sort_keys=False, width=200)
        result = (
            "---\n" + front + "---\n\n" + "\n\n".join([title, *context, BODY_MARK, body]).rstrip() + "\n"
        )
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        install_file(path, result.encode())
        db.execute("INSERT INTO captures (id,created,digest) VALUES (?,?,?)", (uid, created, digest))
        return {"id": uid, "duplicate": False}
