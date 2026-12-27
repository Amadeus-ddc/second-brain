"""Project evidence, search and adoption against disposable simulated stores."""

from __future__ import annotations

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import brain_cli
import desk
import local_answers as local
import progress
from test_inbox import IDS, NOW, linked, seed, writer

DAY = NOW.date().isoformat()
PAGE = {
    "title": "图书", "project": "book", "role": "project", "private": False,
    "summary": "在整理。", "next_step": "核对书目", "date": "2026-12-18",
    "vault_path": "wiki/concepts/book.md",
}
TEXT = """---
title: 图书
project: book
entity_type: project
next_step: 核对书目  # 保留备注
updated: 2026-12-18
tags: [index, demo]
---

# 图书

原有的正文。\x20\x20
"""
CLUE = "图书馆门前出发"


class Vault(unittest.TestCase):
    """A disposable home with three kinds of conversations and one project page."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "vault"
        self.page = self.root / PAGE["vault_path"]
        self.page.parent.mkdir(parents=True)
        self.original = TEXT.replace("\n", "\r\n").encode()
        self.page.write_bytes(self.original)
        self.log = self.root / "wiki/log.md"
        self.log.write_bytes(b"# log\n")
        self.library = Mock()
        self.library.home.return_value = {"projects": [PAGE.copy()]}
        self.config = self.root / ".second-brain/projects.json"
        self.config.parent.mkdir()
        self.config.write_text(json.dumps({"book": ["~/Books"]}))
        seed(self.home)
        self.reach = linked(self.home, self.root)
        self.codex = self.home / ".codex/state_5.sqlite"
        self.t3 = self.home / ".t3/userdata/statev2.sqlite"
        self.claude = self.home / ".claude/projects/书目整理" / (IDS["plain"] + ".jsonl")
        with closing(sqlite3.connect(self.codex)) as db, db:
            db.execute("ALTER TABLE threads ADD COLUMN cwd")
            db.execute("ALTER TABLE threads ADD COLUMN first_user_message TEXT DEFAULT ''")
            db.execute("UPDATE threads SET cwd=?", (str(self.home / "Books/src"),))
        with closing(sqlite3.connect(self.t3)) as db, db:
            db.executescript("""
                ALTER TABLE orchestration_v2_projection_threads ADD COLUMN project_id;
                CREATE TABLE projection_projects(project_id,workspace_root);
                UPDATE orchestration_v2_projection_threads SET project_id='p';
                INSERT INTO orchestration_v2_projection_runs VALUES('ongoing','normal','running',NULL);
            """)
            db.execute("INSERT INTO projection_projects VALUES('p',?)", (str(self.home / "Books"),))

    def read(self, now=NOW):
        return progress.read(self.root, self.library, self.reach, now)["projects"]

    def current(self):
        return progress.current(self.root, self.library, self.reach)

    def entry(self):
        thread = next(r for r in self.read()[0]["conversations"] if r["via"] == "Codex")
        return {"project": "book", "progress": "已规划路线", "next": "核对湖边地图",
                "refs": {thread["id"]: CLUE}, "outdated": True}

    def save(self, entry, now=NOW, until=None):
        payload = {
            "day": now.date().isoformat(), "projects": [entry], "until": (until or now).isoformat(),
        }
        return progress.save(self.root, self.library, self.reach, payload, now)

    def preview(self):
        return progress.adopt(self.root, self.library, "book", DAY)

    def adopt(self):
        return progress.adopt(self.root, self.library, "book", DAY, token=self.preview()["token"])["line"]


class Projects(Vault):
    def test_directory_metadata_and_final_only_search(self):
        rows, _ = local._catalogue(self.reach)
        self.assertEqual({i["workspace"] for i, _ in rows.values() if i["via"] != "Claude Code"},
                         {str(self.home / "Books"), str(self.home / "Books/src")})
        self.assertEqual(local.running(self.reach)[0]["workspace"], str(self.home / "Books"))
        data = local.conversations(self.reach)
        self.assertNotIn("workspace", str(data))
        found = local.search_answers(self.reach, CLUE)
        self.assertEqual(len(found), 1)
        self.assertIn(CLUE, found[0]["snippet"])
        self.assertNotIn("workspace", str(local.conversations(self.reach, found[0]["id"])))
        self.assertNotIn("workspace", str(found))
        self.assertEqual(len(local.search_answers(self.reach, "新书到馆")), 1)
        self.assertFalse(local.search_answers(self.reach, "PROGRESS"))
        hit, = local.search_answers(self.reach, "三本书都已")
        self.assertEqual((hit["via"], hit["page"], hit["at"]), ("Claude Code", 0, 0))
        self.assertFalse(local.search_answers(self.reach, "TOOL_MESSAGE"))
        self.assertFalse(local.search_answers(self.reach, "借阅室的闭馆"))
        self.assertFalse(local.search_answers(self.reach, ".*"))
        self.assertEqual(len(local.search_answers(self.reach, "散步路线")), 1)
        for term in ("", "  ", "甲" * 81):
            with self.assertRaises(ValueError):
                local.search_answers(self.reach, term)

    def test_titles_made_of_links_or_images_say_what_was_asked(self):
        page = "https://www.example.org/research/a-long-name"
        files = "# Files mentioned by the user:\n\n## shot.png: /tmp/shot.png\n\n# My request for Codex:\n"
        # The second value says the title is the user's own words, which stay out of other AIs.
        for title, first, expected, quoted in (
            (page[:30] + "…", f"[{page}]({page})\n讲一下这篇。再看看别的", "讲一下这篇。（example.org）", True),
            (page, page, "链接（example.org）", False),
            ("", page, "链接（example.org）", False),
            ("", f"看看 {page} 说了什么", "看看 说了什么", True),
            (files[:40], files + "这张图对吗？", "这张图对吗？", True),
            (files[:40], files, "图片提问", False),
            ("", "", "未命名对话", False),
            ("整理书单", "帮我把书单整理一下", "整理书单", False),
            ("帮我把书单…", "帮我把书单整理一下", "帮我把书单…", True),
            ("帮我把 书单 整理一下", "帮我把  书单\n整理一下", "帮我把 书单 整理一下", True),
        ):
            self.assertEqual(local._title(title, first), (expected, quoted), title)

    def test_path_uuid_and_claude_custom_title_cache(self):
        with closing(sqlite3.connect(self.codex)) as db, db:
            db.execute("UPDATE threads SET name='# Files mentioned by the user',first_user_message=?",
                       ("第一句话。" + "再问" * 70,))
        with closing(sqlite3.connect(self.t3)) as db, db:
            db.execute("UPDATE orchestration_v2_projection_threads SET title=?", (IDS["plain"],))
            db.execute("""INSERT INTO orchestration_v2_projection_messages
                          VALUES('normal','normal','user',0,0,?)""", (json.dumps({"text": "找书"}),))
        path = self.home / ".claude/projects/-Users-sandbox-Books" / self.claude.name
        path.parent.mkdir()
        self.claude.rename(path)
        with path.open("a") as handle:
            handle.write("\n" + json.dumps({"type": "user", "cwd": str(self.home / "Books"),
                                             "message": {"content": "整理借书记录"}}) + "\n")
        rows, _ = local._catalogue(self.reach)
        self.assertEqual({i["title"] for i, _ in rows.values()}, {"第一句话。", "找书", "整理借书记录"})
        self.assertTrue(all(i["workspace"] for i, _ in rows.values()))
        hits = local._claude_info.cache_info().hits
        local.conversations(self.reach)
        self.assertGreater(local._claude_info.cache_info().hits, hits)
        with path.open("a") as handle:
            for title in ("先前标题", "最终标题"):
                handle.write(json.dumps({"type": "custom-title", "customTitle": title}) + "\n")
            handle.write(json.dumps({"type": "tool", "text": "x" * 400000}) + "\n")
        self.assertEqual(local.search_answers(self.reach, "最终标题")[0]["via"], "Claude Code")
        self.assertFalse(local.search_answers(self.reach, "先前标题"))

    def test_repeated_batches_and_similar_directory_are_excluded(self):
        with closing(sqlite3.connect(self.codex)) as db, db:
            db.execute("UPDATE threads SET cwd=?", (str(self.home / "Books2"),))
        with closing(sqlite3.connect(self.t3)) as db, db:
            for n in range(5):
                key = "batch-" + str(n)
                db.execute("""INSERT INTO orchestration_v2_projection_threads
                              VALUES(?,'codex',?,?,NULL,NULL,'p')""", (key, "长标题" * 20, NOW.isoformat()))
                db.execute("""INSERT INTO orchestration_v2_projection_runs VALUES(?,?,'completed',?)""",
                           (key, key, NOW.isoformat()))
        self.assertNotIn("长标题", str(local.conversations(self.reach)))
        self.assertFalse(local.search_answers(self.reach, "长标题"))
        self.assertEqual([c["via"] for c in self.read()[0]["conversations"]], ["T3"])

    def test_first_running_turn_has_live_time_but_no_final_answer(self):
        with closing(sqlite3.connect(self.t3)) as db, db:
            db.execute("DELETE FROM orchestration_v2_projection_runs WHERE status='completed'")
        live = self.current()[0]["live"]
        self.assertEqual(live["running"], 1)
        self.assertEqual(live["time"], NOW.isoformat())
        self.assertEqual(set(local.running(self.reach)[0]), {"id", "workspace", "title"})
        self.assertFalse(any(c["via"] == "T3" for c in self.read()[0]["conversations"]))

    def test_a_quote_is_what_the_reading_showed_and_never_a_masked_part(self):
        writer(self.home, "plain", int(NOW.timestamp()) - 1, "请[先去](https://example.test)湖边，\n**密码**：AB99888。", 9)
        entry = self.entry()
        uid = next(iter(entry["refs"]))
        for quote in ("〔已隐藏口令〕", "湖边，〔已隐藏口令〕", "AB99888", "https://example.test"):
            with self.assertRaisesRegex(ValueError, "最终答复"):
                self.save({**entry, "refs": {uid: quote}})
        # A link is shown as its words, so copying them has to work.
        self.assertEqual(self.save({**entry, "refs": {uid: "请先去湖边"}}), 1)

    def test_empty_mapping_and_public_page_fallback(self):
        now = self.current()[0]
        self.assertEqual((now["progress"], now["next"], now["day"]),
                         (PAGE["summary"], PAGE["next_step"], PAGE["date"]))
        self.assertEqual(now["live"]["running"], 1)
        self.config.unlink()
        with patch.object(local, "_catalogue", side_effect=AssertionError):
            self.assertEqual(self.read(), [])
            self.assertEqual(self.current(), [])
        self.assertFalse((self.config.parent / "agenda.sqlite3").exists())

    def test_time_window_length_redaction_and_since_last_save(self):
        for n in range(1, 6):
            writer(self.home, "plain", int((NOW - timedelta(hours=n)).timestamp()),
                   "历史记录 https://example.test " + ("字" * 2000), n+1)
        data = self.read()[0]
        messages = next(c["answers"] for c in data["conversations"] if c["via"] == "Codex")
        self.assertEqual([len(m["body"]) for m in messages[1:]], [1800, 1800, 161, 161, 161])
        self.assertNotIn("https:", str(data))
        self.assertFalse(self.read(NOW + timedelta(hours=49))[0]["conversations"])
        self.save(self.entry())
        self.assertFalse(self.read()[0]["conversations"])
        writer(self.home, "plain", int(NOW.timestamp()) + 2, "路线又有更新。", 20)
        later = self.read(NOW + timedelta(seconds=5))[0]
        self.assertEqual(later["conversations"][0]["answers"][0]["body"], "路线又有更新。")
        self.assertEqual(len(later["conversations"][0]["answers"]), 1)
        self.assertEqual(later["last"]["day"], DAY)

    def test_marks_alone_are_no_quote_and_older_evidence_does_not_win(self):
        entry = self.entry()
        key = next(iter(entry["refs"]))
        with self.assertRaises(ValueError):
            self.save({**entry, "refs": {key: "****"}})
        writer(self.home, "plain", int(NOW.timestamp()) + 60, "书已经借到了，明天去还。", 9)
        later = NOW + timedelta(minutes=5)
        self.save({**entry, "progress": "已经借到书", "refs": {key: "书已经借到了"}}, now=later)
        with self.assertRaisesRegex(ValueError, "更新的答复"):
            self.save(entry, now=later, until=NOW)
        self.assertEqual(self.current()[0]["progress"], "已经借到书")

    def test_adoption_keeps_the_header_readable_and_sees_what_became_private(self):
        self.save(self.entry())
        for empty in ("next_step:", "next_step:  # 待填写"):
            self.page.write_text(TEXT.replace("next_step: 核对书目  # 保留备注", empty), encoding="utf-8")
            data = yaml.safe_load(progress._rewrite(self.page.read_bytes(), "book", DAY, "去湖边", "- 一行")[0].decode().split("---")[1])
            self.assertEqual(data["next_step"], "去湖边")
        for extra in ("sources: [raw/audio/a.mp3]", "raw_path: ../raw/markdown/daily-diary-1.md"):
            self.page.write_text(TEXT.replace("project: book", "project: book\n" + extra), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "可见性"):
                self.preview()
        self.page.write_text(TEXT.replace("project: book", "project: book\nsources: ['[[wiki/diary/a.md|甲]]']"), encoding="utf-8")
        self.preview()
        self.page.write_text(TEXT.replace("[index, demo]", "[' private ']"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "可见性"):
            self.preview()

    def test_titles_give_away_no_folder_link_or_unverified_words(self):
        for value in ("-mnt-e-Books", "C--Users-Alice-Budget"):
            self.assertEqual(local._title(value)[0], local.UNNAMED)
        self.assertNotIn("token", local._title("https://example.org?token=abc", "https://example.org?token=abc")[0])
        self.assertTrue(local._title("帮我改一下请假条", None)[1])
        self.assertFalse(local._title("请假条修改", "帮我改一下")[1])

    def test_a_step_the_reader_ticked_off_is_not_offered_again(self):
        task = {"kind": "待办", "project": "book", "source": PAGE["vault_path"], "text": "核对书目",
                "done": True, "created": "2026-12-19T09:00:00+08:00"}
        for done in (True, False):
            with patch.object(progress.Desk, "snapshot", return_value={"notes": [{**task, "done": done}]}):
                expected = "" if done else "核对书目"
                self.assertEqual(self.current()[0]["next"], expected)
                self.assertEqual(progress.brief(self.root, self.library, self.reach)[0]["next"], expected)

    def test_citations_width_and_replacement(self):
        entry = self.entry()
        key = next(iter(entry["refs"]))
        for refs in ({}, {"wrong": CLUE}, {key: "PRIVATE_PROGRESS"}, {key: "图书"}, {key: "假" * 81}):
            with self.assertRaises(ValueError):
                self.save({**entry, "refs": refs})
        with self.assertRaisesRegex(ValueError, "40"):
            self.save({**entry, "progress": "a" * 81})
        self.assertEqual(self.save(entry), 1)
        self.save({**entry, "progress": "更正后的进展", "next": "到湖边", "outdated": False})
        item, = self.current()
        self.assertEqual(item["progress"], "更正后的进展")
        self.assertFalse(item["outdated"])
        self.assertEqual(set(item["refs"][0]), {"id", "title", "via", "time"})
        self.assertNotIn(CLUE, str(item))
        self.assertNotIn("workspace", str(item))

    def test_preview_adoption_byte_preservation_and_duplicate(self):
        self.save(self.entry())
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        shown = self.preview()
        line = shown["line"]
        self.assertEqual((shown["before"], shown["next"]), ("核对书目", "核对湖边地图"))
        self.assertIn("依据：把校园散步路线做成一张地图", line)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.adopt()
        expected = TEXT.replace("next_step: 核对书目", 'next_step: "核对湖边地图"')
        expected = expected.replace("updated: 2026-12-18", "updated: " + DAY)
        expected = expected.replace("# 图书\n", "# 图书\n\n## 近况\n\n" + progress.START + "\n"
                                    + line + "\n" + progress.END + "\n")
        self.assertEqual(self.page.read_bytes(), expected.replace("\n", "\r\n").encode())
        backup, = (self.config.parent / "revisions/pages").glob("*.md")
        self.assertEqual(backup.read_bytes(), self.original)
        self.assertTrue(self.current()[0]["adopted"])
        self.adopt()
        self.assertEqual(self.log.read_text().count("update | book"), 1)
        self.assertEqual(self.page.read_text().count(line), 1)

    def test_existing_block_and_unsafe_yaml_text(self):
        self.page.write_text(TEXT + progress.START + "\n- 旧进展\n" + progress.END + "\n")
        entry = {**self.entry(), "next": "路线: 山下 #补充"}
        self.save(entry)
        line = self.adopt()
        text = self.page.read_text()
        self.assertIn("- 旧进展\n" + line + "\n" + progress.END, text)
        self.assertEqual(yaml.safe_load(text.split("---")[1])["next_step"], entry["next"])

    def test_concurrent_edit_and_private_or_wrong_role(self):
        self.save(self.entry())
        def edit_first(path, payload, **kwargs):
            if path == self.page:
                path.write_bytes(self.original + b"another edit")
            desk.install_file(path, payload, **kwargs)

        with patch.object(progress, "install_file", side_effect=edit_first):
            with self.assertRaises(desk.EditConflict):
                self.adopt()
        self.assertTrue(self.page.read_bytes().endswith(b"another edit"))
        self.assertEqual(self.log.read_bytes(), b"# log\n")
        self.assertFalse(self.current()[0]["adopted"])
        for change in ({"private": True}, {"role": "source"}, {"vault_path": "wiki/../other.md"}):
            self.library.home.return_value = {"projects": [{**PAGE, **change}]}
            with self.assertRaises(ValueError):
                self.adopt()

    def test_answers_that_arrive_while_writing_are_read_next_time(self):
        entry = self.entry()
        writer(self.home, "plain", int((NOW + timedelta(minutes=2)).timestamp()), "地图已经印好，等着装订。", 7)
        self.save(entry, now=NOW + timedelta(minutes=5), until=NOW)
        later = self.read(NOW + timedelta(hours=1))[0]["conversations"]
        self.assertIn("等着装订", str(later))
        self.assertNotIn(CLUE, str(later))
        for until in (NOW + timedelta(hours=1), NOW - timedelta(days=9)):
            with self.assertRaisesRegex(ValueError, "until"):
                self.save(entry, until=until)

    def test_nothing_is_left_out_because_there_was_a_lot(self):
        with closing(sqlite3.connect(self.codex)) as db, db:
            for n in range(8):
                uid = f"99999999-0000-0000-0000-{n:012}"
                IDS[f"many{n}"] = uid
                self.addCleanup(IDS.pop, f"many{n}")
                db.execute(
                    "INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (uid, f"第 {n} 个书架", "", int(NOW.timestamp()), 0, "user", "vscode", "Codex Desktop", None,
                     str(self.home / "Books"), ""),
                )
        for n in range(8):
            for k in range(5):
                stamp = int((NOW - timedelta(minutes=10 * n + k + 1)).timestamp())
                writer(self.home, f"many{n}", stamp, f"书架 {n} 的第 {k} 条结论。" + "补充说明" * 60, k + 1)
        shown = {c["title"]: c["answers"] for c in self.read()[0]["conversations"]}
        for n in range(8):
            answers = shown[f"第 {n} 个书架"]
            self.assertEqual([f"第 {k} 条" in a["body"] for k, a in enumerate(answers)], [True] * 5)
            self.assertLess(len(answers[4]["body"]), 170)
        self.assertGreater(len(shown["第 0 个书架"][0]["body"]), 200)
        self.assertLess(len(shown["第 7 个书架"][0]["body"]), 170)

    def test_a_new_day_needs_a_new_answer(self):
        entry = self.entry()
        self.save(entry)
        with self.assertRaisesRegex(ValueError, "没有新的答复"):
            self.save(entry, now=NOW + timedelta(days=1))
        writer(self.home, "plain", int((NOW + timedelta(hours=20)).timestamp()), "路线走通了，全程四公里。", 7)
        entry["refs"] = {next(iter(entry["refs"])): "全程四公里"}
        self.assertEqual(self.save(entry, now=NOW + timedelta(days=1)), 1)

    def test_a_page_edited_later_is_the_newer_word(self):
        self.save(self.entry())
        self.assertEqual(self.current()[0]["next"], "核对湖边地图")
        newer = {**PAGE, "updated": "2026-12-23", "next_step": "把地图送去装订"}
        self.library.home.return_value = {"projects": [newer]}
        row, = self.current()
        self.assertEqual((row["next"], row["day"], row["refs"], row["outdated"]), ("把地图送去装订", "2026-12-23", [], False))
        self.page.write_bytes(self.original.replace(b"2026-12-18", b"2026-12-23"))
        with self.assertRaisesRegex(ValueError, "又改过"):
            self.preview()

    def test_only_what_was_previewed_can_be_written(self):
        entry = self.entry()
        self.save(entry)
        shown = self.preview()
        self.save({**entry, "next": "换成山路"})
        with self.assertRaisesRegex(ValueError, "重新看一遍"):
            progress.adopt(self.root, self.library, "book", DAY, token=shown["token"])
        shown = self.preview()
        self.page.write_bytes(self.original.replace("核对书目".encode(), "先买地图".encode()))
        with self.assertRaisesRegex(ValueError, "重新看一遍"):
            progress.adopt(self.root, self.library, "book", DAY, token=shown["token"])
        self.assertIn("先买地图", self.page.read_text())
        self.adopt()
        row, = self.current()
        self.assertTrue(row["adopted"])
        self.assertFalse(row["outdated"])

    def test_a_page_made_private_since_the_index_was_built_is_left_alone(self):
        self.save(self.entry())
        for old, changed in (
            ("tags: [index, demo]", "tags: [private]"), ("tags: [index, demo]", "tags: diary"),
            ("tags: [index, demo]", "visibility: private"), ("tags: [index, demo]", "source_type: audio"),
            ("project: book", "project: other"), ("project: book\r\n", ""), ("entity_type: project\r\n", ""),
        ):
            data = self.original.decode().replace(old, changed).encode()
            self.assertNotEqual(data, self.original)
            self.page.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "可见性"):
                self.preview()
            self.assertEqual(self.page.read_bytes(), data)

    def test_the_users_own_words_never_become_a_shared_title(self):
        words = "把校园散步路线做成一张地图"
        with closing(sqlite3.connect(self.codex)) as db, db:
            db.execute("UPDATE threads SET first_user_message=? WHERE id=?", (words + "，地址是示例路 1 号", IDS["plain"]))
        self.assertIn(words, str(local.conversations(self.reach)))
        self.assertNotIn(words, str(local.conversations(self.reach, show=local.shared)))
        self.assertFalse(local.search_answers(self.reach, "散步路线", show=local.shared))
        self.assertNotIn(words, str(self.read()))
        self.save(self.entry())
        self.assertNotIn(words, self.preview()["line"])


class Commands(unittest.TestCase):
    def test_private_rejected_before_reading_vault(self):
        with patch.object(sys, "argv", ["brain", "--private", "projects", "read"]), \
             patch.object(brain_cli, "ensure_workspace", side_effect=AssertionError), \
             patch.object(brain_cli, "refresh", side_effect=AssertionError), patch.object(brain_cli.os, "umask"):
            with self.assertRaisesRegex(ValueError, "私人"):
                brain_cli.main()


if __name__ == "__main__":
    unittest.main()
