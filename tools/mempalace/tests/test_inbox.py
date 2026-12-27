"""Use synthetic message stores. Only the public AI HOT index comes from the vault."""

from __future__ import annotations

import atexit
import datetime as dt
import http.client
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
import agenda
import briefing
import local_answers
import morning
import notes
from local_server import LocalServer
from morning import Morning
from reader import Library
from starter import create
from workspace import Reach

JOBS = {"mail": "automation-3", "canvas": "canvas", "week": "automation"}


def as_shown(path):
    """A pattern for a path inside JSON or a printed dict, where Windows separators are doubled."""
    return re.escape(json.dumps(str(path))[1:-1])


def private_mode(path):
    """Only its owner may read it. Windows keeps no such bits."""
    return os.name == "nt" or path.stat().st_mode & 0o777 == 0o600


def example():
    """One example vault for the whole run, compiled the way a reader would compile it."""
    folder = tempfile.TemporaryDirectory()
    atexit.register(folder.cleanup)
    root = Path(folder.name).resolve() / "vault"
    create(root, demo=True)
    subprocess.run(
        [sys.executable, str(ROOT / "start.py"), "build"], check=True, stdout=subprocess.DEVNULL,
        env={**os.environ, "BRAIN_VAULT": str(root), "BRAIN_SEMANTIC": "off", "PYTHONUTF8": "1"},
    )
    return Library(root / "tmp/mempalace-export")


def linked(home, root=None):
    """Everything connected. Nothing is by default, see test_onboarding."""
    return Reach(root or home, home, {
        "codex_tasks": JOBS, "wechat_daily": str(home / "Documents/wechat-kb/daily"),
        "dialogs": ["codex", "claude", "t3"],
    })


PUBLIC = example()
NOW = dt.datetime(2026, 12, 21, 10, 12, tzinfo=local_answers.LOCAL)
WX = """# 微信晨报 · 2026-12-21

覆盖 12-20 08:30 至 12-21 08:30。

## 要我处理的事

1. **周三前确认读书会的场地**：备选的两间教室都在图书馆。
2. **收齐年末书单**：今晚八点前把推荐的书发给管理员。

## 重点群：周末读书会

社团计划周六去海边，集合时间待定。

## 公众号精读

- **山间小路的地图如何绘制**（地图杂志）：对照了三次手绘的沿途记录。
  <https://mp.weixin.qq.com/s?demo=1&idx=1>

## 公众号要闻（标题）

- **当图书馆遇到夜班读者**（城市观察）

## 其余群

摄影社本周日有外拍活动。
"""
MAIL = """## Outlook 邮件日报 · 12 月 20 日

昨日收到 **6 封邮件**。图书馆通知，下周借阅室的闭馆时间有变，本周五前可在线续借。

### 1. 优先处理

- **图书馆** · 续借手上的两本书。[打开原信](https://example.org/loan)
- **读书会** · 确认周三见面时间。

<heartbeat>
<automation_id>automation-3</automation_id>
<decision>NOTIFY</decision>
<message>请查看邮件推送。</message>
</heartbeat>"""
IDS = {
    key: f"12345678-0000-0000-0000-{i:012}" for i, key in enumerate([*JOBS, "plain", "archived"])
}
SCHEDULE = {
    "mail": MAIL,
    "week": "本周完成了图书目录的整理，新书单已在周日发布。",
    "canvas": "<heartbeat><automation_id>canvas</automation_id><decision>NOTIFY</decision><message>未来 72 小时内没有待交作业，已检查全部课程与小组日历。</message></heartbeat>",
}


def writer(root, key, timestamp, body, ordinal=1):
    with closing(sqlite3.connect(root / ".codex/thread_history_1.sqlite")) as db, db:
        db.execute(
            "INSERT INTO thread_turns VALUES(?,?,?,?,?,?)",
            (IDS[key], ordinal, "completed", timestamp, ordinal, "answer"),
        )
        for name, content, phase in [
            ("answer", body, "final_answer"),
            ("progress", "PRIVATE_PROGRESS", "commentary"),
        ]:
            db.execute(
                "INSERT INTO thread_items VALUES(?,?,?,?,?)",
                (
                    IDS[key],
                    ordinal,
                    name,
                    "agentMessage",
                    json.dumps({"text": content, "phase": phase}),
                ),
            )


def seed(home, now=NOW):
    base = home / ".codex"
    base.mkdir()
    with closing(sqlite3.connect(base / "thread_history_1.sqlite")) as db, db:
        db.execute(
            "CREATE TABLE thread_turns(thread_id,turn_id,status,completed_at,rollout_ordinal,final_agent_item_id)"
        )
        db.execute("CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,item_json)")
    with closing(sqlite3.connect(base / "state_5.sqlite")) as db, db:
        db.execute(
            "CREATE TABLE threads(id,name,title,updated_at,archived,thread_source,source,originator,agent_path)"
        )
        for key, identifier in IDS.items():
            title = "把校园散步路线做成一张地图" if key == "plain" else key
            db.execute(
                "INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    identifier,
                    title,
                    "",
                    int(now.timestamp()),
                    key == "archived",
                    "user",
                    "vscode",
                    "Codex Desktop",
                    None,
                ),
            )
    for key, task in JOBS.items():
        folder = base / "automations" / task
        folder.mkdir(parents=True)
        (folder / "automation.toml").write_text(
            f'status = "ACTIVE"\ntarget_thread_id = "{IDS[key]}"\n'
        )
        date = now.replace(hour={"mail": 9, "canvas": 8, "week": 16}[key], minute=5)
        if key == "week":
            date -= dt.timedelta(days=(now.weekday() + 1) % 7)
        writer(home, key, int(date.timestamp()), SCHEDULE[key])
    writer(home, "plain", int(now.timestamp()), "建议从图书馆门前出发，先走到湖边，沿原路返回。")
    wx = home / "Documents/wechat-kb/daily"
    wx.mkdir(parents=True)
    (wx / f"{now.date()}.md").write_text(WX.replace("2026-12-21", str(now.date())))
    data = home / ".claude/projects/书目整理"
    data.mkdir(parents=True)
    message = {"type": "assistant", "timestamp": now.isoformat(), "isSidechain": False}
    with (data / (IDS["plain"] + ".jsonl")).open("w") as out:
        for reason, value in [("tool_use", "TOOL_MESSAGE"), ("end_turn", "三本书都已列入书单。")]:
            blocks = [
                {"type": "thinking", "thinking": "DO_NOT_DISPLAY"},
                {"type": "text", "text": value},
            ]
            print(
                json.dumps(
                    dict(
                        message,
                        message={"role": "assistant", "stop_reason": reason, "content": blocks},
                    )
                ),
                file=out,
            )
        out.write('{"unfinished":')
    t3 = home / ".t3/userdata"
    t3.mkdir(parents=True)
    with closing(sqlite3.connect(t3 / "statev2.sqlite")) as db, db:
        db.executescript("""
        CREATE TABLE orchestration_v2_projection_threads(thread_id,default_provider,title,updated_at,archived_at,deleted_at);
        CREATE TABLE orchestration_v2_projection_runs(run_id,thread_id,status,completed_at);
        CREATE TABLE orchestration_v2_projection_messages(run_id,thread_id,role,streaming,created_at,payload_json);
        CREATE TABLE orchestration_v2_projection_provider_threads(thread_id,provider,payload_json);
        CREATE TABLE scheduled_tasks(thread_id);
        INSERT INTO scheduled_tasks VALUES('wx');
        """)
        for key in ("wx", "normal", "mcp:test"):
            db.execute(
                "INSERT INTO orchestration_v2_projection_threads VALUES(?,?,?,?,NULL,NULL)",
                (key, "claudeAgent", "图书借阅记录的展示设计", now.isoformat()),
            )
            db.execute(
                "INSERT INTO orchestration_v2_projection_runs VALUES(?,?,'completed',?)",
                (key, key, now.isoformat()),
            )
            for t, msg in enumerate(["PROGRESS", "新书到馆后，可以从书架直接查看借阅记录。"]):
                db.execute(
                    "INSERT INTO orchestration_v2_projection_messages VALUES(?,?,'assistant',0,?,?)",
                    (key, key, t, json.dumps({"text": msg})),
                )


class Digest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        seed(self.home)
        self.reach = linked(self.home)
        self.feed = Morning(PUBLIC, self.reach)

    def items(self, day=""):
        return {r["key"]: r for r in self.feed.edition(day, now=NOW)["rows"]}

    def test_briefing_links_multiple_sources_without_copying_them(self):
        issue = self.feed.edition(now=NOW)
        draft = {
            "day": issue["day"],
            "edition": briefing.edition_id(issue),
            "items": [
                {
                    "id": "new",
                    "kind": "watch",
                    "title": "无需补交的消息",
                    "detail": "只说课程日历的检查结果。",
                    "refs": {"canvas": "没有待交作业"},
                },
                {
                    "id": "new",
                    "kind": "do",
                    "title": "约好读书会",
                    "detail": "请确认周三的时间和地点。",
                    "until": "2026-12-21 14:00",
                    "refs": {"groups": "两间教室都在图书馆", "mail": "确认周三见面时间"},
                },
            ],
        }
        self.assertEqual(briefing.save(self.home, issue, draft), 2)
        path = self.home / ".second-brain/briefings/2026-12-21.json"
        self.assertTrue(private_mode(path))
        saved = path.read_text()
        self.assertNotIn("两间教室", saved)
        self.assertNotIn("PRIVATE_PROGRESS", saved)
        result = briefing.highlights(self.home, issue)
        self.assertFalse(result["partial"])
        self.assertEqual(result["items"][0]["sources"], ["groups", "mail"])
        tomorrow = self.feed.edition(now=NOW + dt.timedelta(days=1))
        tomorrow["rows"] = [{"key": "mail", "state": "waiting"}]
        recap = briefing.with_highlights(self.home, self.feed, tomorrow)["focus"]
        self.assertEqual(recap["day"], issue["day"])
        self.assertEqual(recap["items"], result["items"])
        # A correction flags the combined claim without adding a second, unreviewed excerpt.
        issue["rows"][0]["body"] = "## 邮箱日报\n### 优先核对\n- **新安排** 请周五确认。"
        fresh = briefing.highlights(self.home, issue)
        self.assertTrue(fresh["partial"])
        self.assertEqual(fresh["items"][0]["title"], "约好读书会")
        self.assertTrue(fresh["items"][0]["recheck"])
        self.assertNotIn("新安排", str(fresh))
        self.assertIn("课程日历的检查结果", str(fresh))
        with self.assertRaises(ValueError):
            briefing.save(self.home, issue, draft)
        self.assertEqual(path.read_text(), saved)

    def test_briefing_rejects_unknown_evidence_and_does_not_follow_links(self):
        issue = self.feed.edition(now=NOW)
        row = {"id": "new", "kind": "check", "title": "核对场地", "detail": "等通知。"}
        draft = {"day": issue["day"], "edition": briefing.edition_id(issue), "items": [row]}
        for refs in ({}, {"dialogs": "读书会的场地"}, {"mail": "两间教室都在图书馆"}):
            row["refs"] = refs
            with self.assertRaises(ValueError):
                briefing.save(self.home, issue, draft)
        row["refs"] = {"groups": "两间教室都在图书馆"}
        row["until"] = "2026-12-21 24:75"
        with self.assertRaises(ValueError):
            briefing.save(self.home, issue, draft)
        self.assertFalse((self.home / ".second-brain").exists())
        del row["until"]
        (self.home / ".second-brain").symlink_to(self.home / "Documents", target_is_directory=True)
        with self.assertRaises(ValueError):
            briefing.save(self.home, issue, draft)
        self.assertFalse((self.home / "Documents/briefings").exists())

    def test_early_reports_do_not_turn_noise_into_actions(self):
        issue = self.feed.edition(now=NOW)
        early = briefing.highlights(self.home, issue)
        self.assertFalse(early["written"])
        self.assertIn("收齐年末书单", str(early))
        self.assertNotIn("外拍", str(early))
        self.assertNotIn("example.org", str(early))
        self.assertIn("没有待交作业", str(early))
        canvas = next(x for x in early["items"] if x["sources"] == ["canvas"])
        self.assertEqual(canvas["kind"], "watch")
        key = {"key": "groups", "label": "微信群聊", "state": "ready"}
        result = list(
            briefing.early_entries(
                {
                    **key,
                    "body": "## 要你处理的事\n- 需要确认时间\n- 无需回复\n## 其余群\n- 有人推荐了电影",
                }
            )
        )
        self.assertEqual(result, [("check", "微信群聊", "需要确认时间")])
        self.assertNotIn("AB99888", briefing.for_summary("临时邀请码是 `AB99888`。"))

    def test_day_and_separate_sections(self):
        data = self.items()
        self.assertEqual(data["mail"]["period"], "收件日 12 月 20 日")
        self.assertIn("在线续借", data["mail"]["body"])
        self.assertNotIn("推送", data["mail"]["body"])
        self.assertIn("没有待交", data["canvas"]["body"])
        self.assertNotIn("heartbeat", str(data))
        self.assertIn("外拍", data["groups"]["body"])
        self.assertNotIn("外拍", data["official"]["body"])
        self.assertIn("地图杂志", data["official"]["body"])
        self.assertNotIn("地图杂志", data["groups"]["body"])
        self.assertEqual(data["week"]["state"], "weekly")
        self.assertEqual(data["week"]["previous"], "2026-12-20")
        self.assertIn("图书目录", self.items("2026-12-20")["week"]["body"])
        self.assertNotIn("body", self.items("2026-12-20")["mail"])
        self.assertNotIn("PRIVATE_PROGRESS", str(data))
        for day in ("2026-02-30", "../secret", "2026-12-22"):
            with self.assertRaises(ValueError):
                self.items(day)

    def test_late_update_and_failure_do_not_masquerade_as_empty(self):
        self.assertNotIn("body", self.items("2026-12-19")["mail"])
        stamp = dt.datetime(2026, 12, 18, 16, 2, tzinfo=dt.timezone.utc).timestamp()
        writer(self.home, "mail", int(stamp), "今天的邮件摘要未能生成。", 2)
        self.assertEqual(self.items("2026-12-19")["mail"]["state"], "warning")
        writer(self.home, "mail", int(stamp) + 70, "昨天收到 0 封邮件。", 3)
        writer(self.home, "mail", int(stamp) + 150, "已收到，会按规则执行。", 4)
        after = self.items("2026-12-19")["mail"]
        self.assertEqual(
            (after["stamp"], after["state"], after["period"]),
            ("00:03", "ready", "收件日 12 月 18 日"),
        )
        (self.home / ".codex/automations/automation-3/automation.toml").write_text("invalid")
        self.assertEqual(self.items()["mail"]["state"], "error")

    def test_an_incomplete_check_is_never_shown_as_a_clean_one(self):
        def report(text, key="canvas"):
            return morning._issue(key, "2026-12-21", text)["state"]

        for text in (
            "今天的课程检查覆盖不完整。补查课程时连接中断，请打开日历查看。",
            "今天的课程检查未完成。页面跳到了登录页，无法核实未来 72 小时的截止项目。",
            "本次检查未完成：浏览器多次超时，不能据此声称没有作业。",
            "未来 72 小时内已核实 1 项待交。读书报告于周三截止。" + "说明" * 80 + "补查小组日历时连接中断，本次覆盖不完整。",
        ):
            self.assertEqual(report(text), "warning", text[:20])
        for text in (
            "未来三天暂无待完成作业。其余课程及小组日历没有到期的作业。",
            "未来 72 小时内有 1 项完成状态待确认。所属模块尚未发布，暂时无法确认是否需要提交。",
        ):
            self.assertEqual(report(text), "ready", text[:20])
        self.assertEqual(report("本周完成首轮训练，对照评测尚未完成，暂不能判断收益。", "week"), "ready")
        row = {"key": "canvas", "label": "课程", "state": "warning"}
        self.assertEqual(list(briefing.early_entries({**row, "body": "今天的课程检查未完成。"})), [])
        found, = briefing.early_entries({**row, "body": "已核实 1 项待交。本次覆盖不完整。"})
        self.assertEqual(found[0], "check")
        self.assertIn("body", self.items()["groups"])

    def test_search_is_local_and_not_a_chat_index(self):
        hits = self.feed.search("地图杂志", "official")["matches"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["day"], "2026-12-21")
        self.assertFalse(self.feed.search("三本书", "groups")["matches"])
        self.assertFalse(self.feed.search("PRIVATE_PROGRESS")["matches"])
        self.assertFalse(self.feed.search("三本书都已列入书单")["matches"])

    def test_several_words_have_to_appear_together_before_a_part_counts(self):
        both = self.feed.search("图书馆 夜班读者")["matches"]
        self.assertEqual([m["key"] for m in both], ["official"])
        self.assertNotIn("missing", both[0])
        # Nothing has all three. The closest is offered with what it lacks.
        part = self.feed.search("图书馆 夜班读者 火星")["matches"]
        self.assertEqual((part[0]["key"], part[0]["missing"]), ("official", ["火星"]))
        self.assertGreater(len(part), 1)
        self.assertEqual(self.feed.search("火星 木星")["matches"], [])
        # Quotation marks keep a phrase in one piece.
        self.assertEqual(self.feed.search('"图书馆 夜班读者"')["matches"], [])
        self.assertEqual(len(self.feed.search("“当图书馆遇到夜班读者”")["matches"]), 1)

        def ask(query):
            return local_answers.search_answers(self.reach, query)

        # The title and different answers of one conversation count together.
        writer(self.home, "plain", int(NOW.timestamp()) + 60, "后来改成骑车，先去湖边。", 5)
        hit, = ask("散步路线 骑车 门前")
        self.assertEqual((hit["via"], hit["at"], hit["term"]), ("Codex", 0, "骑车"))
        self.assertNotIn("missing", hit)
        self.assertEqual({h["via"]: h["missing"] for h in ask("湖边 借阅记录 火星")},
                         {"Codex": ["借阅记录", "火星"], "T3": ["湖边", "火星"]})
        for query in ("", " ", "一" * 81):
            with self.assertRaisesRegex(ValueError, "1 至 80"):
                ask(query)
        # Looking at one assistant only, its partial matches are not pushed out by another's full one.
        self.assertEqual([h["via"] for h in local_answers.search_answers(self.reach, "骑车 借阅记录", source="claude")], ["T3"])
        self.assertEqual({h["source"] for h in ask("骑车")}, {"codex"})

    def test_what_is_hidden_never_decides_which_conversations_come_back(self):
        """Two answers that read the same after cleaning must be found by the same searches."""
        results = []
        for n, secret in enumerate(("密码：AB99888", "口令是「CD77666」")):
            writer(self.home, "plain", int(NOW.timestamp()) + 60 + n, f"湖边集合，{secret}。", 5 + n)
            results.append([
                [(h["via"], h["snippet"], h.get("missing")) for h in local_answers.search_answers(
                    self.reach, query, clean_up=briefing.for_summary)]
                for query in ("湖边 AB99888", "已隐藏口令", "湖边 已隐藏口令", "集合 AB99888 CD77666", "AB99888")
            ])
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0][-1], [])
        self.assertTrue(results[0][2])

    def test_all_three_assistants_are_listed_but_not_what_scripts_ran(self):
        with closing(sqlite3.connect(self.home / ".t3/userdata/statev2.sqlite")) as db, db:
            db.execute("UPDATE orchestration_v2_projection_threads SET default_provider='antigravity' WHERE thread_id='normal'")
        folder = self.home / ".claude/projects/-private-tmp-demo-scratchpad"
        folder.mkdir()
        source = self.home / ".claude/projects/书目整理" / (IDS["plain"] + ".jsonl")
        (folder / (IDS["archived"] + ".jsonl")).write_bytes(source.read_bytes())
        threads = local_answers.conversations(self.reach)["threads"]
        self.assertEqual(sorted((t["source"], t["via"]) for t in threads),
                         [("claude", "Claude Code"), ("codex", "Codex"), ("gemini", "T3")])

    def test_reject_symlink_and_incomplete_wechat(self):
        folder = self.home / "Documents/wechat-kb/daily"
        (folder / "2026-12-19.md").symlink_to(folder / "2026-12-21.md")
        (folder / "2026-12-20.md").write_text("# 微信晨报\n\n## 群聊\n\n有新活动")
        self.assertEqual(self.items("2026-12-19")["groups"]["state"], "error")
        self.assertEqual(self.items("2026-12-20")["official"]["state"], "error")
        self.assertIn("有新活动", self.items("2026-12-20")["groups"]["body"])

    def test_stopped_feed_keeps_the_day_it_broke_and_recovers(self):
        folder = self.home / "Documents/wechat-kb/daily"
        notes = {
            "2026-12-15": "",
            "2026-12-16": "公众号从 12-15 起没同步，今天只有群聊。",
            "2026-12-17": "公众号还是没更新。",
            "2026-12-18": "<!-- 来源 official 断更 2026-12-15 -->",
            "2026-12-19": "公众号已恢复同步。",
        }
        for day, note in notes.items():
            text = WX.replace("2026-12-21", day).replace("## 要我处理的事", note + "\n\n## 要我处理的事")
            (folder / (day + ".md")).write_text(text)
        for day in ("2026-12-16", "2026-12-17", "2026-12-18"):
            row = self.items(day)["official"]
            self.assertEqual((row["state"], row["since"]), ("stale", "2026-12-15"), day)
            self.assertEqual(row["message"], "12.15 后没更新")
            # One broken feed must not cast doubt on the group chats beside it.
            self.assertEqual(self.items(day)["groups"]["state"], "ready")
        self.assertNotIn("<!--", self.items("2026-12-18")["groups"]["intro"])
        for day in ("2026-12-15", "2026-12-19"):
            self.assertEqual(self.items(day)["official"]["state"], "ready", day)

    def test_stopped_feed_is_read_clause_by_clause_and_never_guesses_a_date(self):
        for text, expected in (
            ("群聊已同步，公众号没同步。", {"official": ""}),
            ("公众号正常，群聊没同步。", {}),
            ("公众号还没恢复同步，停在 12-16。", {"official": "2026-12-16"}),
            ("群聊从 12-10 起补读，公众号没更新。", {"official": ""}),
            ("公众号订阅号还是没同步：近 24 小时只拿到 9 个服务号的推送。", {"official": ""}),
            ("公众号昨天没更新，现在已经补上。", {}),
            ("公众号昨天已补上，今天又没更新。", {"official": ""}),
            ("公众号从 12-28 起断更。", {"official": "2025-12-28"}),
            ("公众号没更新，群消息已同步。", {"official": ""}),
            ("公众号停在 12-15，群消息停在 12-18。", {"official": "2026-12-15"}),
            ("公众号没更新。群里转发的公众号文章都已补上，其余正常。", {"official": ""}),
            ("公众号没更新。邮件从 12-18 起正常。今天已经同步。", {"official": ""}),
            ("覆盖 12-20 08:30 至 12-21 08:30。有的群没更新。", {}),
        ):
            self.assertEqual(morning.stopped(text, "2026-12-20"), expected, text)
        folder = self.home / "Documents/wechat-kb/daily"
        for day, note in (("2026-12-16", "公众号没更新。"), ("2026-12-17", "公众号停在 12-14。"),
                          ("2026-12-19", "公众号没更新。")):
            text = WX.replace("2026-12-21", day).replace("## 要我处理的事", note + "\n\n## 要我处理的事")
            (folder / (day + ".md")).write_text(text)
        (folder / "2026-12-18.md").write_text(WX.replace("2026-12-21", "2026-12-18"))
        self.assertEqual(self.items("2026-12-16")["official"]["message"], "12.14 后没更新")
        self.assertEqual(self.items("2026-12-19")["official"]["message"], "没更新")

    def test_on_demand_only_and_final_answers(self):
        # A reporting thread is hidden, but the project chat hosting the editor stays readable.
        editor = self.home / ".codex/automations/daily-editor"
        editor.mkdir()
        (editor / "automation.toml").write_text(
            f'target_thread_id = "{IDS["plain"]}"\n'
            'prompt = "运行 ./brain briefing guide，照它的步骤做。"\n'
        )
        report = "<heartbeat><automation_id>daily-editor</automation_id><decision>DONT_NOTIFY</decision></heartbeat>"
        writer(self.home, "plain", int((NOW + dt.timedelta(hours=6)).timestamp()), report, 2)
        get, read = local_answers.conversations, local_answers.codex_answers

        def only_the_editor(home, identifier):
            self.assertEqual(identifier, IDS["plain"])
            return read(home, identifier)

        with (
            patch.object(local_answers, "claude_answers", side_effect=AssertionError),
            patch.object(local_answers, "codex_answers", side_effect=only_the_editor),
            patch.object(local_answers, "_t3_answers", side_effect=AssertionError),
        ):
            data = get(self.reach)
        self.assertEqual(data["unavailable"], [])
        self.assertEqual(len(data["threads"]), 3)
        self.assertNotIn("body", str(data))
        # The editor's own run is not a conversation, so it does not move the thread to the top.
        self.assertEqual(next(t["time"] for t in data["threads"] if t["via"] == "Codex")[:16], "2026-12-21T10:12")
        for item in data["threads"]:
            detail = get(self.reach, item["id"])
            self.assertEqual(len(detail["answers"]), 1)
            self.assertIn(
                {"T3": "新书到馆", "Claude Code": "三本书", "Codex": "图书馆门前"}[item["via"]],
                detail["answers"][0]["body"],
            )
            self.assertNotRegex(str(detail), "PROGRESS|DO_NOT_DISPLAY|TOOL_MESSAGE")
        for key in ["../data", "0" * 24]:
            with self.assertRaises(ValueError):
                get(self.reach, key)

    def test_http_scope(self):
        with LocalServer(PUBLIC, 0, desk_root=self.home, read_only=True, inbox=self.feed) as server:
            thread = threading.Thread(
                target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
            )
            thread.start()

            def request(path, key="", **extra):
                headers = {"X-Library-Key": server.token, "X-Inbox-Key": key, **extra}
                with closing(
                    http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                ) as client:
                    client.request("GET", path, headers=headers)
                    response = client.getresponse()
                    return response.status, response.read().decode()

            try:
                self.assertNotIn(server.inbox_key, request("/")[1])
                for path in ("overview", "edition", "search?q=AI", "dialogs"):
                    url = "/api/personal/" + path
                    self.assertEqual(request(url)[0], 403)
                    self.assertEqual(request(url, "wrong")[0], 403)
                    self.assertEqual(
                        request(url, server.inbox_key, Origin="https://example.org")[0], 403
                    )
                    self.assertEqual(request(url, server.inbox_key)[0], 200)
                self.assertNotIn("body", request("/api/personal/overview", server.inbox_key)[1])
                self.assertNotIn(
                    "focus", json.loads(request("/api/personal/overview", server.inbox_key)[1])
                )
                self.assertIn(
                    "focus", json.loads(request("/api/personal/edition", server.inbox_key)[1])
                )
                self.assertEqual(request("/api/personal/edition?path=x", server.inbox_key)[0], 404)
                self.assertFalse((self.home / ".second-brain").exists())
            finally:
                server.shutdown()
                thread.join()


class Window(unittest.TestCase):
    """The routes behind the second key, against a store dated today."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        now = dt.datetime.now(local_answers.LOCAL)
        self.day = now.date().isoformat()
        seed(self.home, now)
        self.reach = linked(self.home)
        self.feed = Morning(PUBLIC, self.reach)
        self.refreshed = []

    def open(self, **options):
        options = {"inbox": self.feed, "refresh": lambda: self.refreshed.append(True), **options}
        server = LocalServer(options.pop("library", PUBLIC), 0, desk_root=self.home, **options)
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    def request(self, server, path, body=None, **changes):
        headers = {
            "X-Library-Key": server.token,
            "X-Inbox-Key": server.inbox_key or "x" * 43,
            "Origin": server.url[:-1],
            "Content-Type": "application/json",
            **changes,
        }
        with closing(http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as client:
            client.request(
                "GET" if body is None else "POST",
                "/api/personal/" + path,
                None if body is None else json.dumps(body).encode(),
                headers,
            )
            response = client.getresponse()
            text = response.read().decode()
            return response.status, json.loads(text) if response.status == 200 else text

    def test_new_reads_need_the_second_key_and_a_launched_window(self):
        paths = ("answers?q=%E5%9B%BE%E4%B9%A6%E9%A6%86", "projects", "talk", "badge", "notes?q=AI")
        writes = {
            "mark": {"day": self.day, "id": "0" * 12, "action": "done", "expect": 0},
            "adopt": {"project": "second-brain", "day": self.day, "token": ""},
            "note": {"id": "0" * 12, "action": "wrong", "expect": ""},
        }
        server = self.open()
        for path in paths:
            self.assertEqual(self.request(server, path)[0], 200, path)
            for bad in ({"X-Inbox-Key": ""}, {"X-Library-Key": "no"}, {"Origin": "https://example.org"}):
                self.assertEqual(self.request(server, path, **bad)[0], 403, (path, bad))
            # An ordinary window never holds a second key, whatever it sends.
        ordinary = self.open(inbox=None)
        private = self.open(inbox=None, library=Library(ROOT / "tmp/mempalace-export", private=True))
        for window in (ordinary, private):
            for path in (*paths, "overview", "edition", "dialogs", "search?q=AI"):
                self.assertEqual(self.request(window, path)[0], 403, path)
            for path, body in writes.items():
                self.assertEqual(self.request(window, path, body)[0], 403, path)
        self.assertEqual(self.request(server, "badge?day=x")[0], 404)
        self.assertEqual(self.request(server, "answers")[0], 404)
        self.assertEqual(self.request(server, "answers?q=")[0], 400)
        self.assertFalse((self.home / ".second-brain").exists())

    def test_marks_are_guarded_undoable_and_blocked_when_read_only(self):
        server = self.open()
        focus = self.request(server, "edition")[1]["focus"]
        first = next(v for v in focus["items"] if v["kind"] == "check")
        data = {"day": self.day, "id": first["id"], "action": "done", "expect": 0}
        before = self.request(server, "badge")[1]["open"]
        for changes, status in (
            ({"X-Inbox-Key": ""}, 403),
            ({"Origin": ""}, 403),
            ({"Origin": "https://example.org"}, 403),
            ({"Sec-Fetch-Site": "cross-site"}, 403),
            ({"Content-Type": "text/plain"}, 415),
        ):
            self.assertEqual(self.request(server, "mark", data, **changes)[0], status, changes)
        for body, status in (
            ([], 400),
            ({**data, "more": 1}, 404),
            ({**data, "day": "2026-01-01"}, 400),
            ({**data, "id": "f" * 12}, 400),
            ({**data, "action": "erase"}, 400),
            ({**data, "expect": "0"}, 400),
            ({**data, "id": "x" * 50000}, 413),
        ):
            self.assertEqual(self.request(server, "mark", body)[0], status, str(body)[:80])
        self.assertEqual(self.request(server, "mark?x=1", data)[0], 404)
        self.assertEqual(self.request(server, "delete", data)[0], 404)
        locked = self.open(read_only=True)
        self.assertEqual(self.request(locked, "mark", data)[0], 403)
        self.assertFalse((self.home / ".second-brain").exists())

        status, focus = self.request(server, "mark", data)
        self.assertEqual(status, 200)
        self.assertEqual([v["id"] for v in focus["handled"]], [first["id"]])
        self.assertEqual(self.request(server, "badge")[1]["open"], before - 1)
        # The state belongs to the vault, so another window agrees at once.
        self.assertEqual(self.request(locked, "badge")[1]["open"], before - 1)
        # Undo names the decision it takes back. A stale one leaves the newer decision alone.
        undo = {**data, "action": "undo", "expect": focus["handled"][0]["action"]}
        self.assertEqual(self.request(server, "mark", {**undo, "expect": undo["expect"] + 1})[0], 400)
        focus = self.request(server, "mark", undo)[1]
        self.assertIn(first["id"], [v["id"] for v in focus["items"]])
        self.assertEqual(self.request(server, "badge")[1]["open"], before)
        # The reader's own open tasks are part of the same number.
        task = {"id": "e" * 32, "kind": "待办", "text": "买打印纸", "source": "", "project": "", "anchor": "", "quote": ""}
        server.desk.update("capture", task)
        self.assertEqual(self.request(server, "badge")[1]["open"], before + 1)
        server.desk.update("done", {"id": task["id"], "done": True})
        self.assertEqual(self.request(server, "badge")[1]["open"], before)

    def test_adoption_previews_first_then_writes_one_page(self):
        page = next(p for p in PUBLIC.home()["projects"] if p["project"] == "field-notes")
        file = self.home / page["vault_path"]
        file.parent.mkdir(parents=True)
        file.write_text(
            "---\nproject: field-notes\nentity_type: project\nnext_step: 旧的一步\n"
            "updated: 2026-01-01\n---\n\n# 示例\n\n正文\n"
        )
        original = file.read_bytes()
        with agenda.connection(self.home, write=True) as db:
            db.execute(
                "INSERT INTO progress VALUES('field-notes',?,'接口跑通','写说明',0,?,?,0)",
                (self.day, json.dumps([{"title": "示例对话"}]), self.day),
            )
        server = self.open()
        data = {"project": "field-notes", "day": self.day, "token": ""}
        status, shown = self.request(server, "adopt", data)
        self.assertEqual(status, 200)
        self.assertIn("接口跑通。下一步：写说明（依据：示例对话）", shown["line"])
        self.assertEqual(shown["before"], "旧的一步")
        self.assertEqual(file.read_bytes(), original)
        for changes in ({"token": True}, {"token": "yes"}, {"token": "0" * 64}, {"day": "2026-01-01"}):
            self.assertEqual(self.request(server, "adopt", {**data, **changes})[0], 400, changes)
        self.assertEqual(file.read_bytes(), original)
        self.assertFalse(self.refreshed)
        self.assertEqual(self.request(server, "adopt", {**data, "token": shown["token"]})[0], 200)
        self.assertIn(shown["line"], file.read_text())
        self.assertIn('next_step: "写说明"', file.read_text())
        self.assertEqual(self.refreshed, [True])

    def test_a_kept_line_can_be_struck_out_and_restored(self):
        now = dt.datetime.now(local_answers.LOCAL)
        chat = next(t for t in local_answers.conversations(self.reach)["threads"] if t["via"] == "Codex")
        notes.save(self.home, PUBLIC, self.reach, {
            "day": now.date().isoformat(), "until": now.isoformat(), "drop": [],
            "add": [{"subject": "散步", "text": "先走到湖边，再原路返回", "refs": {chat["id"]: "沿原路返回"}}],
        }, now)
        server = self.open()
        group, = self.request(server, "projects")[1]["notes"]
        line, = group["notes"]
        self.assertEqual((group["subject"], line["from"][0]["id"]), ("散步", chat["id"]))
        self.assertEqual(len(self.request(server, "notes?q=%E6%B9%96%E8%BE%B9")[1]["notes"]), 1)
        self.assertEqual(self.request(server, "notes?q=")[0], 400)
        data = {"id": line["id"], "action": "wrong", "expect": ""}
        for body, status in (
            ({**data, "action": "erase"}, 400), ({**data, "id": "../x"}, 400), ({**data, "id": 7}, 400),
            ({"id": line["id"], "action": "wrong"}, 404),
        ):
            self.assertEqual(self.request(server, "note", body)[0], status, body)
        self.assertEqual(self.request(self.open(read_only=True), "note", data)[0], 403)
        status, result = self.request(server, "note", data)
        self.assertEqual((status, result["notes"]), (200, []))
        undo = {**data, "action": "undo"}
        self.assertEqual(self.request(server, "note", undo)[0], 400)
        restored = self.request(server, "note", {**undo, "expect": result["changed"]})[1]["notes"]
        self.assertEqual(restored[0]["subject"], "散步")

    def test_talk_origin_is_loopback_or_nothing(self):
        server = self.open()
        file = self.home / ".t3/userdata/server-runtime.json"
        for origin, expected in (
            ("http://127.0.0.1:3773", "http://127.0.0.1:3773"),
            ("http://127.0.0.1:3773.example.org", ""),
            ("https://example.org", ""),
            ("http://127.0.0.1:3773/pair#token=x", ""),
            (None, ""),
        ):
            file.write_text(json.dumps({"origin": origin, "token": "PRIVATE"}))
            self.assertEqual(self.request(server, "talk"), (200, {"origin": expected}))
        file.unlink()
        self.assertEqual(self.request(server, "talk"), (200, {"origin": ""}))


if __name__ == "__main__":
    unittest.main()
