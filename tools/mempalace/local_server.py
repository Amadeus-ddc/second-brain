"""Loopback reader. Only profile actions and registered inbox drafts are writable."""

from __future__ import annotations

import argparse
import datetime as dt
import errno
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import briefing
import bulletins
import catalog
import local_answers
import notes
import progress
from desk import Desk, EditConflict
from morning import Morning

WEB = Path(__file__).resolve().parent / "web"
ASSETS = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/reading.js": ("reading.js", "text/javascript"),
    "/following.js": ("following.js", "text/javascript"),
    "/inbox.js": ("inbox.js", "text/javascript"),
    "/inbox.css": ("inbox.css", "text/css"),
    "/today.js": ("today.js", "text/javascript"),
    "/today.css": ("today.css", "text/css"),
    "/projects.js": ("projects.js", "text/javascript"),
    "/talk.js": ("talk.js", "text/javascript"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
    "/ui.js": ("ui.js", "text/javascript"),
    "/views.js": ("views.js", "text/javascript"),
    "/panels.js": ("panels.js", "text/javascript"),
    "/reader.js": ("reader.js", "text/javascript"),
    "/day.webp": ("day.webp", "image/webp"),
    "/night.webp": ("night.webp", "image/webp"),
    "/art.svg": ("art.svg", "image/svg+xml"),
    "/reader.css": ("reader.css", "text/css"),
    "/panels.css": ("panels.css", "text/css"),
}


def shelves(lib):
    """Use the same order and labels as the vault's own curated reading lists."""
    with lib.connection() as db:
        paths = {
            row[0]
            for row in db.execute(
                "SELECT path FROM pages WHERE private<=? AND role IN ('review','decision','knowledge')",
                (int(lib.private),),
            )
        }
        if not db.execute(
            "SELECT 1 FROM pages WHERE path='wiki/index.md' AND private<=?", (int(lib.private),)
        ).fetchone():
            return []
    body = lib.read("wiki/index.md", for_web=True)["body"]
    result = []
    for part in re.split(r"(?m)^## +", body)[1:]:
        heading, _, lines = part.partition("\n")
        entries = []
        for line in lines.splitlines():
            if not line.lstrip().startswith(("- ", "* ")):
                continue
            links = list(catalog.WIKILINK.finditer(line))
            for link in links:
                path, title = link.groups()
                if path not in paths:
                    continue
                note = line[link.end() :].strip(" \t\u3000—-·") if len(links) == 1 else ""
                entries.append({"page": path, "title": title, "note": catalog.clean(note)})
        if entries:
            result.append({"title": catalog.clean(heading), "entries": entries})
    return result


def talk_origin(home):
    """Where the running T3 Code answers on this Mac. Loopback only, or nothing."""
    try:
        file = home / ".t3/userdata/server-runtime.json"
        origin = json.loads(file.read_bytes())["origin"] if file.stat().st_size < 65536 else ""
        return origin if re.fullmatch(r"http://127\.0\.0\.1:\d{2,5}", origin) else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def front(lib):
    from workspace import DEMO

    data = lib.home()
    data["demo"] = DEMO
    data["vaultName"] = lib.directory.parents[1].name
    data["today"] = dt.date.today().isoformat()
    data["shelves"] = shelves(lib)
    data["events"] = lib.timeline(limit=500)["events"]
    headlines = []
    if data["latest"]:
        issue = lib.read(data["latest"][0]["vault_path"], for_web=True)
        headlines = bulletins.headlines(issue["body"])
    data["headlines"] = headlines
    return data


def api(lib, path, params):
    get = params.get
    if path == "/api/front":
        return front(lib)
    if path == "/api/home":
        return {**lib.home(), "today": dt.date.today().isoformat()}
    if path == "/api/timeline":
        return lib.timeline(
            as_of=get("as_of"),
            project=get("project"),
            kind=get("kind"),
            since=get("since"),
            limit=500,
        )
    if path == "/api/review":
        return lib.review(days=int(get("days", "7")), end=get("end"))
    if path == "/api/pages":
        return lib.pages(role=get("role"))
    if path == "/api/resume":
        return lib.resume(get("project", ""), get("as_of"))
    if path == "/api/read":
        return lib.read(get("page", ""), for_web=True)
    if path == "/api/search":
        return lib.search(get("q", ""), role=get("role"), limit=40)
    raise KeyError()


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    # A browser may keep the old connection in FIN_WAIT after a restart. Reuse
    # the local address on POSIX, never share the port with an active listener.
    allow_reuse_address = os.name == "posix"
    # Each window loads about twenty files at once and HTTP/1.0 opens a connection for each.
    request_queue_size = 128

    def __init__(self, library, port, *, desk_root=None, read_only=False, refresh=None, inbox=None):
        self.library = library
        self.desk = Desk(library, desk_root or library.directory.parents[1], read_only=read_only)
        self.refresh = refresh
        self.refresh_lock = threading.Lock()
        self.token = secrets.token_urlsafe(32)
        # Only the launching window receives this second key. The HTML and the
        # normal library key alone never grant access to external conversations.
        self.inbox = inbox
        self.inbox_key = secrets.token_urlsafe(32) if inbox else None
        try:
            super().__init__(("127.0.0.1", port), Handler)
        except OSError as error:
            if error.errno == errno.EADDRINUSE:
                raise ValueError(
                    f"本机端口 {port} 正在使用，请省略 --port 自动选择空闲端口。"
                ) from error
            raise
        self.host = "127.0.0.1:" + str(self.server_port)
        self.url = "http://" + self.host + "/"

    def personal(self, path, params):
        if path == "/api/personal/overview" and not params:
            issue = self.inbox.edition()
            issue["rows"] = [
                {k: row[k] for k in ("key", "label", "state")} for row in issue["rows"]
            ]
            return issue
        if path == "/api/personal/edition" and params.keys() <= {"day"}:
            issue = self.inbox.edition(params.get("day", ""))
            return briefing.with_highlights(self.desk.root, self.inbox, issue)
        if path == "/api/personal/search" and params.keys() <= {"q", "source"}:
            return self.inbox.search(params.get("q", ""), params.get("source", ""))
        if path == "/api/personal/dialogs" and params.keys() <= {"id", "page"}:
            page = params.get("page", "0")
            if not re.fullmatch("[0-9]{1,4}", page):
                raise ValueError("请选择有效的页码。")
            return local_answers.conversations(self.inbox.home, params.get("id", ""), int(page))
        if path == "/api/personal/answers" and "q" in params and params.keys() <= {"q", "source"}:
            source = params.get("source", "")
            return {"answers": local_answers.search_answers(self.inbox.home, params["q"], 20, source=source)}
        if path == "/api/personal/projects" and not params:
            return {
                "projects": progress.current(self.desk.root, self.library, self.inbox.home),
                "notes": self.kept(),
            }
        if path == "/api/personal/notes" and params.keys() == {"q"}:
            return {"notes": notes.match(notes.current(self.desk.root), params["q"])}
        if path == "/api/personal/talk" and not params:
            return {"origin": talk_origin(self.inbox.home)}
        if path == "/api/personal/badge" and not params:
            own = sum(n["kind"] == "待办" and not n["done"] for n in self.desk.snapshot()["notes"])
            return {"open": briefing.badge(self.desk.root, self.inbox, own)}
        raise KeyError()

    def kept(self):
        groups = notes.grouped(notes.current(self.desk.root))
        return [{"subject": subject, "notes": rows} for subject, rows in groups.items()]

    def personal_update(self, path, data):
        """The only writes behind the second key. The desk's own store is never involved."""
        if not isinstance(data, dict):
            raise ValueError("需要 JSON 对象。")
        if path == "/api/personal/mark" and data.keys() == {"day", "id", "action", "expect"}:
            # `expect` is the decision being undone, so one window cannot undo another's.
            if type(data["expect"]) is not int:
                raise ValueError("请刷新后再试。")
            return briefing.mark(
                self.desk.root, self.inbox, data["day"], data["id"], data["action"], data["expect"]
            )
        if path == "/api/personal/note" and data.keys() == {"id", "action", "expect"}:
            now = dt.datetime.now(dt.timezone.utc)
            stamp = notes.correct(self.desk.root, data["id"], data["action"], now, expect=data["expect"])
            return {"notes": self.kept(), "changed": stamp}
        if path == "/api/personal/adopt" and data.keys() == {"project", "day", "token"}:
            token = data["token"]
            if not isinstance(token, str) or not re.fullmatch(r"(?:[0-9a-f]{64})?", token):
                raise ValueError("请重新打开预览。")
            result = progress.adopt(
                self.desk.root, self.library, data["project"], data["day"], token=token
            )
            if token and self.refresh:
                with self.refresh_lock:
                    self.refresh()
            return result
        raise KeyError()


class Handler(BaseHTTPRequestHandler):
    timeout = 12

    def log_message(self, fmt, *args):
        pass  # Searches, page names and diary excerpts do not belong in access logs.

    def send(self, code, content, ctype="text/plain"):
        if isinstance(content, str):
            content = content.encode("utf-8")
        self.send_response(code)
        self.send_header(
            "Content-Type", ctype if ctype.startswith("image/") else ctype + "; charset=utf-8"
        )
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'none'; img-src 'self'; connect-src 'self'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        self.handle_request(post=False)

    def do_POST(self):
        self.handle_request(post=True)

    def handle_request(self, *, post):
        try:
            if self.headers.get("Host") != self.server.host:
                return self.send(403, "仅允许本机访问。")
            parsed = urlsplit(self.path)
            if not post and parsed.path in ASSETS:
                filename, ctype = ASSETS[parsed.path]
                data = (WEB / filename).read_bytes()
                if filename == "index.html" and not self.server.library.private:
                    data = data.decode("utf-8").replace(
                        'name="library-key" content=""',
                        'name="library-key" content="' + self.server.token + '"',
                    )
                return self.send(200, data, ctype)
            if not parsed.path.startswith("/api/"):
                return self.send(404, "找不到页面。")
            if (
                self.headers.get("Origin", "" if post else self.server.url[:-1])
                != self.server.url[:-1]
                or self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none")
                or not secrets.compare_digest(
                    self.headers.get("X-Library-Key", "").encode(), self.server.token.encode()
                )
            ):
                return self.send(403, "请从本机启动入口重新打开。")
            inbox_access = self.server.inbox_key and secrets.compare_digest(
                self.headers.get("X-Inbox-Key", "").encode(), self.server.inbox_key.encode()
            )
            private = parsed.path.startswith("/api/personal/")
            if private and not inbox_access:
                return self.send(403, "请从第二大脑应用或本机启动脚本进入。")
            if private and not post:
                fields = parse_qs(parsed.query, max_num_fields=3, keep_blank_values=True)
                if any(len(v) != 1 for v in fields.values()):
                    raise ValueError("请检查汇总选项。")
                result = self.server.personal(parsed.path, {k: v[0] for k, v in fields.items()})
            elif post:
                if self.server.desk.read_only:
                    return self.send(403, "当前窗口为只读模式。")
                if not re.fullmatch("/api/(?:desk|personal)/[a-z-]+", parsed.path) or parsed.query:
                    return self.send(404, "没有该接口。")
                if self.headers.get_content_type() != "application/json" or self.headers.get(
                    "Transfer-Encoding"
                ):
                    return self.send(415, "请使用 JSON。")
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 48 * 1024:
                    return self.send(413, "内容过长，请分开保存。")
                self.connection.settimeout(8)
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                if private:
                    result = self.server.personal_update(parsed.path, data)
                    return self.send(200, json.dumps(result, ensure_ascii=False), "application/json")
                if (
                    parsed.path == "/api/desk/settings"
                    and isinstance(data, dict)
                    and "startInbox" in data
                    and not inbox_access
                ):
                    return self.send(403, "只能在有汇总权限的窗口更改启动设置。")
                if parsed.path == "/api/desk/refresh":
                    if data != {}:
                        raise ValueError("刷新只读取本项目的笔记。")
                    if self.server.refresh:
                        with self.server.refresh_lock:
                            self.server.refresh()
                    with self.server.library.connection() as db:
                        built = catalog.metadata(db)["built"]
                    result = {"ok": True, "built": built, "today": dt.date.today().isoformat()}
                else:
                    result = self.server.desk.update(parsed.path.split("/")[-1], data)
            elif parsed.path == "/api/desk":
                result = self.server.desk.snapshot()
                result["digest"] = bulletins.digest(
                    self.server.library, result["preferences"]["following"]
                )
            else:
                params = {k: v[0] for k, v in parse_qs(parsed.query, max_num_fields=8).items()}
                result = api(self.server.library, parsed.path, params)
                if parsed.path == "/api/review":
                    result["digest"] = bulletins.digest(
                        self.server.library, self.server.desk.following(), result
                    )
            return self.send(200, json.dumps(result, ensure_ascii=False), "application/json")
        except (UnicodeError, RecursionError, json.JSONDecodeError):
            return self.send(400, "请检查文字编码或 JSON 格式。")
        except KeyError:
            return self.send(404, "没有该接口。")
        except EditConflict as error:
            return self.send(409, str(error))
        except ValueError as error:
            return self.send(400, str(error))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (sqlite3.Error, OSError):
            if post or self.path.startswith(("/api/desk", "/api/personal")):
                return self.send(503, "无法打开本机数据，请检查文件夹权限与剩余磁盘空间。")
            return self.send(503, "索引暂时不可用，请稍后重试或在终端运行 ./brain build。")


def serve(library, args, *, refresh=None):
    parser = argparse.ArgumentParser(prog="./brain serve")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--read-only", action="store_true", help="禁止保存、写入及阅读进度更新")
    parser.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--inbox", action="store_true", help="在启动窗口中开放私人汇总和按需读取对话结论"
    )
    opt = parser.parse_args(args)
    if not 0 <= opt.port < 65536:
        raise ValueError("端口超出范围")
    if opt.inbox and (library.private or not (opt.desktop or opt.open)):
        raise ValueError("请使用 ./brain serve --inbox --open。私人日记仍用单独的入口。")
    inbox = Morning(library) if opt.inbox else None
    with LocalServer(
        library, opt.port, read_only=opt.read_only, refresh=refresh, inbox=inbox
    ) as server:
        link = server.url + ("#key=" + server.token if library.private else "")
        if server.inbox_key:
            link += "#desk=" + server.inbox_key
        if inbox:
            # The first full-text look at past answers reads cold files. Do it before it is needed.
            threading.Thread(
                target=lambda: local_answers.search_answers(inbox.home, "第二大脑", 1), daemon=True
            ).start()
        if opt.desktop:
            print(link, flush=True)
            # The app owns its local process. It should also exit if the app is force-quit.
            parent = os.getppid()
            server.timeout = 1
            while parent != 1 and os.getppid() == parent:
                server.handle_request()
            return 0
        print(
            "私人模式 · 请勿分享此窗口或地址"
            if library.private
            else "本机阅读模式 · 未开放私人日记"
        )
        print(
            "正在打开本机窗口，请勿分享启动地址。"
            if opt.open and (library.private or inbox)
            else link,
            flush=True,
        )
        print("保留此窗口即可继续使用。按 Control+C 停止。", flush=True)
        if opt.open and not webbrowser.open(link):
            print(link, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n本机阅读器已关闭。", file=sys.stderr)
    return 0
