"""End-to-end tests use a new workspace, never the developer's notes."""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import briefing
import local_answers
import navigation
import notes
import progress
from desk import Desk
from inbox_tools import InboxTools
from local_server import LocalServer
from morning import Morning
from reader import Library
from starter import create
from workspace import Reach


class ReaderTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "Test 资料库"
        self.lib = Library(self.root / "tmp/mempalace-export")

    def brain(self, *args, body=""):
        result = subprocess.run(
            [sys.executable, str(REPO / "start.py"), *args],
            cwd=self.root.parent,
            env={
                **os.environ,
                "BRAIN_VAULT": str(self.root),
                "BRAIN_SEMANTIC": "off",
                "PYTHONUTF8": "1",
            },
            capture_output=True,
            encoding="utf-8",
            input=body,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout[:400])
        return result.stdout

    def seed(self):
        create(self.root, demo=True)
        summary = json.loads(self.brain("check"))
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["unresolved_links"], 0)

    def test_empty_then_write_and_rebuild(self):
        self.brain("init")
        self.assertTrue(json.loads(self.brain("check"))["ok"])
        rows = Morning(self.lib).edition()["rows"]
        self.assertFalse(any(r.get("body") for r in rows))
        desk = Desk(self.lib, self.root)
        data = {"id": "d" * 32, "kind": "想法", "text": "明天去看海"}
        desk.update("capture", data)
        self.assertTrue(desk.update("capture", data)["duplicate"])
        self.assertTrue(desk.file(data["id"]).is_file())
        self.brain("build")
        self.assertTrue(desk.file(data["id"]).is_file())
        self.assertFalse(json.loads(self.brain("search", "明天去看海"))["results"])

    def test_demo_search_timeline_and_mcp(self):
        self.seed()
        self.assertIn("河岸声音地图", self.brain("search", "声音地图"))
        self.assertIn("地图", self.brain("resume", "field-notes"))
        self.assertEqual(len(json.loads(self.brain("timeline"))["events"]), 2)
        self.brain("sync", "--check")
        request = {"jsonrpc": "2.0", "method": "tools/list", "id": 101}
        tools = json.loads(self.brain("mcp-server", body=json.dumps(request) + "\n"))["result"][
            "tools"
        ]
        self.assertTrue(tools)
        self.assertFalse(any("dialog" in tool["name"] for tool in tools))

    def test_private_diary_excluded(self):
        self.seed()
        diary = self.root / "wiki/diary/private.md"
        diary.write_text(
            "---\ntitle: 隐藏观察\nstatus: active\nupdated: 2024-04-05\nsources: [wiki/log.md]\n---\n蓝靛候鸟",
            encoding="utf8",
        )
        self.brain("build")
        self.assertNotIn("隐藏观察", self.brain("search", "蓝靛候鸟"))
        self.assertIn("隐藏观察", self.brain("--private", "search", "蓝靛候鸟"))

    def test_generated_lists_leave_private_pages_out(self):
        self.seed()
        page = self.root / "wiki/concepts/family.md"
        for private in ("tags: [private]", "sources: [raw/audio/call.mp3]", "visibility: private"):
            page.write_text(
                f"---\ntitle: 家里的事\nentity_type: project\nproject: family\nnext_step: 周五复诊\n{private}\n---\n\n# 家里的事\n",
                encoding="utf8",
            )
            navigation.update(self.root, quiet=True)
            self.assertNotIn("周五复诊", (self.root / "wiki/projects/README.md").read_text(encoding="utf8"))

    def test_reports_and_revisions(self):
        self.seed()
        result = json.loads(self.brain("briefing", "read"))
        self.assertEqual(len([r for r in result["reports"] if r.get("body")]), 6)
        result["items"] = [
            {
                "id": "new",
                "kind": "check",
                "title": "核实集合地点",
                "detail": "向领队确认。",
                "refs": {"groups": "图书馆南门", "mail": "南门小厅"},
            }
        ]
        self.brain("briefing", "save", body=json.dumps(result))
        self.assertTrue(json.loads(self.brain("briefing", "status"))["current"])
        (self.root / "reports" / result["day"] / "mail.md").write_text(
            "集合地点已变更。", encoding="utf8"
        )
        issue = Morning(self.lib).edition()
        # It stays on the page, saying that its source has changed since.
        item, = briefing.highlights(self.root, issue)["items"]
        self.assertTrue(item["recheck"])
        with self.assertRaises(ValueError):
            briefing.save(self.root, issue, result)
        self.assertFalse(json.loads(self.brain("briefing", "status"))["current"])

    def test_file_only_by_default_and_opt_in(self):
        self.seed()
        missing = self.root.parent / "mock-home"
        with (
            patch.object(local_answers, "codex_db", side_effect=AssertionError),
            patch.object(local_answers, "history_db", side_effect=AssertionError),
            patch.object(local_answers, "t3_db", side_effect=AssertionError),
        ):
            feed = Morning(self.lib, home=missing)
            feed.edition()
            dialogs = local_answers.conversations(Reach(self.root, missing))
            self.assertEqual(dialogs["unavailable"], [])
            # Neither does anything built on top of the conversations, whatever is asked of it.
            access, now = Reach(self.root, missing), datetime.now(local_answers.LOCAL)
            (self.root / ".second-brain").mkdir(exist_ok=True)
            (self.root / ".second-brain/projects.json").write_text('{"field-notes": ["~/"]}')
            self.assertEqual({c["via"] for c in notes.read(self.root, self.lib, access, now)["conversations"]}, {"Markdown"})
            progress.read(self.root, self.lib, access, now)
            self.assertEqual(local_answers.running(access), [])
            tools = InboxTools(self.root, self.lib, access)
            self.assertIn("芦苇湾", str(tools.search("芦苇湾")["conversations"]))
            tools.wake_up(), tools.projects(), tools.opening()
            self.assertEqual(len(dialogs["threads"]), 2)
            self.assertNotIn("芦苇湾", str(dialogs))
            thread = next(t for t in dialogs["threads"] if t["source"] == "claude")
            self.assertIn(
                "芦苇湾", str(local_answers.conversations(Reach(self.root, missing), thread["id"]))
            )
        external = self.root.parent / "external"
        external.mkdir()
        (external / "2024-01-01.md").write_text(
            "## 社区\n周末慢跑\n## 公众号\n阅读推荐", encoding="utf8"
        )
        settings = self.root / "sources.json"
        settings.write_text(json.dumps({"wechat_daily": str(external)}))
        feed = Morning(self.lib, home=missing)
        rows = {r["key"]: r for r in feed.edition("2024-01-01")["rows"]}
        self.assertIn("慢跑", rows["groups"]["body"])
        self.assertNotIn("阅读推荐", rows["groups"]["body"])
        self.assertIn("阅读推荐", rows["official"]["body"])
        settings.write_text(json.dumps({"codex_tasks": {"mail": "../unsafe"}}))
        with self.assertRaises(ValueError):
            Morning(self.lib, home=missing)

    def test_http_scope(self):
        self.seed()
        with LocalServer(self.lib, 0, inbox=Morning(self.lib), read_only=True) as server:
            worker = threading.Thread(
                target=server.serve_forever, kwargs={"poll_interval": 0.03}, daemon=True
            )
            worker.start()

            def get(path, access=False):
                headers = {"X-Library-Key": server.token}
                if access:
                    headers["X-Inbox-Key"] = server.inbox_key
                with closing(
                    http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=4)
                ) as conn:
                    conn.request("GET", path, headers=headers)
                    r = conn.getresponse()
                    self.assertEqual(r.getheader("Cache-Control"), "no-store")
                    return r.status, r.read().decode()

            try:
                self.assertNotIn(server.inbox_key, get("/")[1])
                for part in ("edition", "dialogs", "overview", "search?q=A"):
                    self.assertEqual(get("/api/personal/" + part)[0], 403)
                    self.assertEqual(get("/api/personal/" + part, True)[0], 200)
                self.assertNotIn("focus", get("/api/personal/overview", True)[1])
                self.assertIn("南门小厅", get("/api/personal/edition", True)[1])
                self.assertEqual(get("/api/personal/dialogs?id=../secrets", True)[0], 400)
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
