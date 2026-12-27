"""First-run scenarios with a temporary HOME and no external accounts or network."""

import gzip
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
from contextlib import closing
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import aihot_daily
import local_answers
import sources
from workspace import Reach

DAY = "2024-04-05"


def issue(items):
    return {
        "schemaVersion": 1,
        "report": {
            "date": DAY,
            "lead": None,
            "windowStart": "2024-04-04T00:00:00Z",
            "windowEnd": "2024-04-05T00:00:00Z",
            "sections": [{"label": "观察", "items": items}],
            "highlights": items,
            "flashes": [],
        },
    }


class Onboarding(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "空白 库"

    def cli(self, *args, ok=True):
        result = subprocess.run(
            [sys.executable, str(HERE.parents[1] / "start.py"), *map(str, args)],
            cwd=self.home,
            env={
                **os.environ,
                "BRAIN_VAULT": str(self.root),
                "BRAIN_SEMANTIC": "off",
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
                "PYTHONUTF8": "1",
            },
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr[:500])
        return result.stdout

    def test_select_one_note_and_answer(self):
        note = self.home / "试走手记.md"
        note.write_bytes("---\ntags: [private]\n---\n竹林倒影".encode())
        public = self.home / "路线.md"
        public.write_text("东边第三个渡口", encoding="utf-8")
        answer = self.home / "备选方案.md"
        answer.write_text("在河堤看芦苇", encoding="utf-8")
        self.cli("sources", "add", "note", note, "--visibility", "local", ok=False)
        first = json.loads(self.cli("sources", "add", "note", note))
        self.assertEqual(first["state"], "added")
        self.assertEqual(
            next((self.root / "raw/imports").glob("*.md")).read_bytes(), note.read_bytes()
        )
        self.assertEqual(len(list((self.root / "raw/imports").iterdir())), 1)
        self.assertEqual(json.loads(self.cli("sources", "add", "note", note))["state"], "existing")
        self.cli("sources", "add", "note", public, "--visibility", "local")
        self.cli("sync")
        audit = json.loads(self.cli("check"))
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["raw_mapped"], 2)
        self.assertFalse(json.loads(self.cli("search", "竹林倒影"))["results"])
        self.assertIn("试走手记", self.cli("--private", "search", "竹林倒影"))
        self.assertIn("路线", self.cli("search", "第三个渡口"))
        self.cli("sources", "add", "other", answer)
        status = self.cli("sources", "status", "--dialogs")
        self.assertNotIn("备选方案", status)
        self.assertNotIn("在河堤", status)
        self.assertEqual(json.loads(status)["dialogs"]["by_source"], {"other": 1})
        listing = local_answers.conversations(Reach(self.root, self.home))
        selected = listing["threads"][0]["id"]
        self.assertNotIn("在河堤", str(listing))
        value = local_answers.conversations(Reach(self.root, self.home), selected)
        self.assertIn("在河堤", value["answers"][0]["body"])
        self.assertFalse(json.loads(self.cli("briefing", "status"))["sources"])

    def test_connect_verify_override_and_disconnect(self):
        folder = self.home / "晨报"
        folder.mkdir()
        report = folder / f"{DAY}.md"
        report.write_text("## 重点群\n今夜到站\n## 公众号精读\n静水流深", encoding="utf-8")
        self.cli("sources", "link", "wechat", folder)
        self.cli("sources", "link", "claude")
        self.cli("sources", "link", "wechat", self.home, ok=False)
        status = self.cli("sources", "status", "--day", DAY)
        for secret in ("今夜到站", "静水流深", str(folder)):
            self.assertNotIn(secret, status)
        rows = json.loads(status)["reports"]
        self.assertEqual(rows["groups"]["via"], "wechat_daily")
        self.assertEqual(rows["official"]["state"], "ready")
        selected = self.home / "summary.md"
        selected.write_text("活动改为明天", encoding="utf-8")
        self.cli("sources", "add", "groups", selected, "--day", DAY)
        self.cli("sources", "add", "groups", report, "--day", DAY, ok=False)
        self.cli("sources", "unlink", "wechat")
        status = json.loads(self.cli("sources", "status", "--day", DAY))
        self.assertEqual(status["reports"]["groups"]["via"], "file")
        self.assertNotEqual(status["reports"]["official"]["state"], "ready")
        self.assertEqual(status["configured"]["dialogs"], ["claude"])
        self.assertTrue(report.is_file())
        self.assertEqual(
            (self.root / "reports" / DAY / "groups.md").read_bytes(), selected.read_bytes()
        )

    def test_existing_task_only_publishes_its_completed_report(self):
        identifier = str(uuid.uuid4())
        task = self.home / ".codex/automations/my-mail"
        task.mkdir(parents=True)
        (task / "automation.toml").write_text(
            f'target_thread_id = "{identifier}"\nstatus = "ACTIVE"\n', encoding="utf8"
        )
        with closing(sqlite3.connect(self.home / ".codex/thread_history_1.sqlite")) as db:
            db.executescript("""
                CREATE TABLE thread_turns (thread_id, turn_id, status, completed_at,
                                          final_agent_item_id, rollout_ordinal);
                CREATE TABLE thread_items (thread_id, turn_id, item_id, item_type, item_json);
            """)
            db.execute(
                "INSERT INTO thread_turns VALUES (?,1,'completed',?,2,1)",
                (identifier, DAY + "T00:30:00Z"),
            )
            for i, value in enumerate(["未完成", "邮箱日报 今天没有新邮件"], 1):
                db.execute(
                    "INSERT INTO thread_items VALUES (?,1,?,'agentMessage',?)",
                    (identifier, i, json.dumps({"text": value})),
                )
            db.commit()
        self.cli("sources", "link", "mail", "../bad", ok=False)
        self.cli("sources", "link", "mail", "my-mail")
        state = self.cli("sources", "status", "--day", DAY)
        self.assertNotIn(identifier, state)
        self.assertNotIn("my-mail", state)
        self.assertEqual(
            json.loads(state)["reports"]["mail"],
            {"state": "ready", "via": "codex_task", "active": True},
        )
        data = self.cli("briefing", "read", "--day", DAY)
        self.assertIn("今天没有新邮件", data)
        self.assertNotIn("未完成", data)

    def test_date_bound_compressed_daily_and_no_refetch(self):
        self.cli("init")
        item = {
            "title": "林中传感器",
            "source": {"name": "观察站"},
            "links": {"aihot": "https://aihot.news/items/example"},
            "summary": "测量树高",
        }
        data = issue([item])
        response = io.BytesIO(gzip.compress(json.dumps(data).encode()))
        response.status = 200
        response.headers = Message()
        response.headers["Content-Type"] = "application/json"
        response.headers["Content-Encoding"] = "gzip"
        with patch.object(aihot_daily, "build_opener") as opener:
            opener.return_value.open.return_value = response
            self.assertEqual(sources.daily(self.root, DAY)["items"], 1)
            self.assertEqual(sources.daily(self.root, DAY)["state"], "existing")
            opener.return_value.open.assert_called_once()
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, "https://aihot.news/api/v1/dailies/" + DAY)
            self.assertEqual(request.get_header("Accept-encoding"), "gzip")
            self.assertIsNone(request.data)
        state = json.loads(self.cli("sources", "status", "--day", DAY))
        self.assertEqual(state["reports"]["ai"], {"state": "ready", "via": "file"})
        text = (self.root / "reports" / DAY / "ai.md").read_text(encoding="utf8")
        self.assertEqual(text.count("林中传感器"), 1)
        self.assertIn("2024-04-05 08:00", text)
        self.assertIn("观察站", text)

    def test_daily_distinguishes_missing_empty_and_wrong_date(self):
        with patch.object(aihot_daily, "build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError("", 404, "", {}, None)
            self.assertEqual(sources.daily(self.root, DAY)["state"], "not_published")
        with patch.object(aihot_daily, "fetch", return_value=issue([])):
            with self.assertRaises(ValueError):
                sources.daily(self.root, "2024-04-04")
            self.assertFalse((self.root / "reports").exists())
            self.assertEqual(sources.daily(self.root, DAY)["items"], 0)
        self.assertIn(
            "没有新增", (self.root / "reports" / DAY / "ai.md").read_text(encoding="utf8")
        )
