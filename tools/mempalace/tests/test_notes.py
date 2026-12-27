"""Lines kept between conversations: evidence, what replaces what, reminders and the last word."""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import sys
import unittest
from contextlib import closing
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import agenda
import briefing
import inbox_tools
import local_answers as local
import notes
import progress
from test_inbox import IDS, NOW, as_shown, writer
from test_progress import CLUE, DAY, Vault
from test_tools import adapter

LATER = NOW + dt.timedelta(hours=1)


class Kept(Vault):
    def setUp(self):
        super().setUp()
        with closing(sqlite3.connect(self.codex)) as db, db:
            # One conversation outside every registered project.
            db.execute("UPDATE threads SET cwd=? WHERE id=?", (str(self.home / "Trips"), IDS["plain"]))
        self.chat = local._key("Codex", IDS["plain"])

    def save(self, add=(), drop=(), now=NOW, **extra):
        payload = {
            "day": now.date().isoformat(), "until": now.isoformat(), "add": list(add), "drop": list(drop),
        }
        return notes.save(self.root, self.library, self.reach, {**payload, **extra}, now)

    def note(self, text="周六去湖边散步", subject="散步路线", **extra):
        return {"subject": subject, "text": text, "refs": {self.chat: CLUE}, **extra}

    def kept(self):
        return notes.current(self.root)

    def items(self):
        with agenda.connection(self.root) as db:
            return agenda.records(db)

    def item(self, uid=""):
        """The reminder behind a line, which is the only one unless named."""
        with agenda.connection(self.root) as db:
            linked = notes.records(db)[uid or self.kept()[0]["id"]]["item"]
            return agenda.records(db).get(linked)

    def on_the_page(self, day, **more):
        focus = briefing.highlights(self.root, {"day": day, "today": day, "time": "12:00", "rows": [], **more})
        return {k: [v["title"] for v in focus[k]] for k in ("items", "carry", "handled", "later") if focus[k]}

    def test_a_line_keeps_its_words_its_day_and_where_it_came_from(self):
        self.assertEqual(self.save([self.note("周六去湖边散步。")]), {"added": 1, "changed": 0, "closed": 0, "kept": 1})
        row, = self.kept()
        self.assertEqual((row["subject"], row["text"], row["day"]), ("散步路线", "周六去湖边散步", DAY))
        place, = row["from"]
        self.assertEqual((place["key"], place["id"]), ("chat", self.chat))
        self.assertNotIn(CLUE, str(row))
        # A report of the day, or of an earlier one, is evidence just as well.
        for key, text in ((f"{DAY} groups", "书单今晚八点前交"), ("groups", "推荐的书要发给管理员收齐")):
            self.save([self.note(text, "读书会", refs={key: "今晚八点前把推荐的书发给管理员"})])
            row = next(r for r in self.kept() if r["text"] == text)
            self.assertEqual(row["from"], [{"day": DAY, "key": "groups"}])

    def test_quotes_must_exist_where_they_are_said_to_be(self):
        for refs, words in (
            ({}, "refs"), ({self.chat: "从来没有说过的话"}, "没找到这句原话"), ({self.chat: "图书"}, "4 个"),
            ({f"{DAY} mail": "邮件里没有的话"}, "没找到这句原话"), ({"0" * 24: CLUE}, "不是对话编号"),
            ({f"{DAY} diary": CLUE}, "不是对话编号"), ({self.chat: CLUE * 20}, "引文应为一行，最多 80"),
        ):
            with self.assertRaisesRegex(ValueError, words):
                self.save([self.note(refs=refs)])
        self.assertEqual(self.kept(), [])

    def test_what_reading_shows_can_be_quoted_as_it_stands(self):
        body = "**集合地点**改了：\n\n- 先到[图书馆](https://example.org/map)门口\n- 再去湖边，密码：AB99888"
        writer(self.home, "plain", int(NOW.timestamp()) + 60, body, 9)
        shown = next(c for c in notes.read(self.root, self.library, self.reach, LATER)["conversations"] if c["id"] == self.chat)
        text = " ".join(shown["answers"][0]["body"].split())
        self.save([self.note("改到图书馆门口集合", refs={self.chat: text[:text.index("再去")]})], now=LATER)
        for quote in ("湖边，〔已隐藏口令〕", "密码：AB99888"):
            with self.assertRaises(ValueError):
                self.save([self.note("别的事情", refs={self.chat: quote})], now=LATER)

    def test_nothing_secret_or_oversized_is_kept(self):
        for text, words in (
            ("登录密码是「AB99888」", "口令"), ("证件号 1234 5678 9012", "证件号"),
            ("一" * 61, "最多 60"), ("两行\n文字", "一行"), ("地图见 https://example.org/map", "链接"),
            ("把结果发到 a@example.org", "邮箱"), ("先运行 `rm -r x`", "命令"),
            ("到了打 6123 4567", "电话"), ("护照 E12345678 要带", "证件号"),
        ):
            with self.assertRaisesRegex(ValueError, words):
                self.save([self.note(text)])
        # The quotes are kept for good as well, and so is the reason for letting something go.
        writer(self.home, "plain", int(NOW.timestamp()), "活动在周日，联系人电话 13800138000，记得带伞。", 3)
        with self.assertRaisesRegex(ValueError, "引文会一直留着"):
            self.save([self.note("周日有活动", refs={self.chat: "联系人电话 13800138000"})])
        # A date and a time are not an account number.
        self.save([self.note("改到 2026-12-28 19:00 在 2026-12-29 前确认", refs={self.chat: "活动在周日"})])
        with self.assertRaisesRegex(ValueError, "why"):
            self.save(drop=[{"id": self.kept()[0]["id"], "why": "打 13800138000 取消了"}])

    def test_a_newer_line_takes_over_and_says_what_it_replaced(self):
        self.save([self.note("计划 12 月 24 日开课", "陶艺班")])
        old, = self.kept()
        with self.assertRaisesRegex(ValueError, "replaces"):
            self.save([self.note("计划 12 月 25 日开课", "陶艺班")], now=LATER)
        self.save([self.note("计划 12 月 25 日开课", "陶艺班", replaces=old["id"])], now=LATER)
        new, = self.kept()
        self.assertEqual(new["before"], [{"text": "计划 12 月 24 日开课", "day": DAY}])
        # Nothing refers to the old one any more, and it cannot be used twice.
        with self.assertRaisesRegex(ValueError, "没有记着"):
            self.save([self.note("别的说法", replaces=old["id"])], now=LATER)
        with agenda.connection(self.root) as db:
            row = notes.records(db)[old["id"]]
        self.assertEqual((row["state"], row["next"], row["refs"][0]["quote"]), ("replaced", new["id"], CLUE))

    def test_several_lines_can_be_merged_and_a_failed_save_changes_nothing(self):
        self.save([self.note("先看地图"), self.note("再约摄影社的人")])
        ids = [r["id"] for r in self.kept()]
        with self.assertRaises(ValueError):
            self.save([self.note("地图看过了，周六和摄影社一起去", replaces=ids), self.note("")], now=LATER)
        self.assertEqual({r["id"] for r in self.kept()}, set(ids))
        done = self.save([self.note("地图看过了，周六和摄影社一起去", replaces=ids)], now=LATER)
        self.assertEqual(done, {"added": 0, "changed": 1, "closed": 0, "kept": 1})
        self.assertEqual(len(self.kept()[0]["before"]), 2)

    def test_there_is_a_limit_and_repeats_are_refused(self):
        with patch.object(notes, "LIMIT", 2):
            self.save([self.note("先看地图"), self.note("再约摄影社的人")])
            with self.assertRaisesRegex(ValueError, "最多记 2 条"):
                self.save([self.note("第三件完全不同的事情")], now=LATER)
            self.save([self.note("第三件完全不同的事情")], [{"id": self.kept()[0]["id"], "why": "用不上了"}], now=LATER)
        self.assertEqual(len(self.kept()), 2)
        with self.assertRaisesRegex(ValueError, "差不多"):
            self.save([self.note("第三件完全不同的事情。")], now=LATER)
        # The same sentence can be true of something else, or be a second case of the same thing.
        self.save([self.note("第三件完全不同的事情", "别的事")], now=LATER)
        self.save([self.note("第三件完全不同的事情！", distinct=True)], now=LATER)

    def test_the_reader_has_the_last_word(self):
        self.save([self.note("他打算每天早起跑步", remind={"on": DAY, "title": "早起跑步"})])
        row, = self.kept()
        self.assertEqual(self.on_the_page(DAY), {"items": ["早起跑步"]})
        stamp = notes.correct(self.root, row["id"], "wrong", LATER)
        # Its reminder goes with it and leaves nothing behind that could be taken back by itself.
        self.assertEqual((self.kept(), self.items(), self.on_the_page(DAY)), ([], {}, {}))
        listed = notes.read(self.root, self.library, self.reach, LATER)
        self.assertEqual(listed["notes"], [])
        self.assertNotIn("早起跑步", json.dumps(listed, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "标过不对"):
            self.save([self.note("他打算每天早起跑步了")], now=LATER)
        for uid, action, expect in (
            ("0" * 12, "wrong", ""), (row["id"], "delete", ""), ("../x", "wrong", ""), (row["id"], "wrong", ""),
            (row["id"], "undo", ""), (row["id"], "undo", "2026-01-01"),
        ):
            with self.assertRaises(ValueError):
                notes.correct(self.root, uid, action, LATER, expect=expect)
        notes.correct(self.root, row["id"], "undo", LATER, expect=stamp)
        self.assertEqual(self.kept()[0]["id"], row["id"])
        self.assertEqual(self.on_the_page(DAY), {"items": ["早起跑步"]})
        # Marked again elsewhere. The first window's undo belongs to the first mark.
        notes.correct(self.root, row["id"], "wrong", LATER + dt.timedelta(seconds=1))
        with self.assertRaisesRegex(ValueError, "刚更新过"):
            notes.correct(self.root, row["id"], "undo", LATER, expect=stamp)

    def test_a_line_called_wrong_does_not_come_back_through_the_days_file(self):
        self.save([self.note(remind={"on": DAY, "title": "去湖边"})])
        uid, (row,) = self.item()["id"], self.kept()
        mail = {"key": "mail", "label": "邮件", "state": "ready", "body": "周三见面时间不变，请带上借书证。"}
        issue = {"day": DAY, "today": DAY, "time": "12:00", "rows": [mail]}
        entry = {"id": uid, "kind": "do", "title": "去湖边，带上借书证", "detail": "", "refs": {"mail": "请带上借书证"}}
        briefing.save(self.root, issue, {"day": DAY, "edition": briefing.edition_id(issue), "items": [entry]})
        self.assertEqual(self.on_the_page(DAY, rows=[mail]), {"items": ["去湖边，带上借书证"]})
        stamp = notes.correct(self.root, row["id"], "wrong", LATER)
        for day in (DAY, agenda.shift(DAY, 1)):
            self.assertEqual(self.on_the_page(day), {}, day)
        self.assertEqual(briefing.read(self.root, issue)["open"], [])
        # Another entry saved meanwhile must not write it back either.
        other = {"id": "new", "kind": "do", "title": "续借两本书", "detail": "", "refs": {"mail": "周三见面时间不变"}}
        briefing.save(self.root, issue, {"day": DAY, "edition": briefing.edition_id(issue), "items": [other]})
        self.assertEqual(self.on_the_page(DAY, rows=[mail]), {"items": ["续借两本书"]})
        notes.correct(self.root, row["id"], "undo", LATER, expect=stamp)
        self.assertEqual(sorted(self.on_the_page(DAY, rows=[mail])["items"]), ["去湖边，带上借书证", "续借两本书"])

    def test_an_open_window_cannot_touch_what_the_daily_run_replaced(self):
        self.save([self.note("他打算每天早起跑步")])
        row, = self.kept()
        self.save([self.note("改成傍晚跑步", replaces=row["id"])], now=LATER)
        with self.assertRaisesRegex(ValueError, "刚更新过"):
            notes.correct(self.root, row["id"], "wrong", LATER)

    def test_a_reminder_the_reader_put_off_survives_being_called_wrong_and_back(self):
        self.save([self.note(remind={"on": DAY, "title": "去湖边"})])
        agenda.mark(self.root, self.item()["id"], "later", day=DAY, now=LATER)
        row, = self.kept()
        stamp = notes.correct(self.root, row["id"], "wrong", LATER)
        notes.correct(self.root, row["id"], "undo", LATER, expect=stamp)
        self.assertEqual(self.on_the_page(DAY), {"later": ["去湖边"]})

    def test_a_date_waits_quietly_and_then_joins_that_day(self):
        soon = agenda.shift(DAY, 2)
        self.save([self.note(remind={"on": soon, "title": "明早去湖边，带上地图", "detail": "八点图书馆门口"})])
        for day in (DAY, agenda.shift(DAY, 1)):
            self.assertEqual(self.on_the_page(day), {}, day)
        waiting, = notes.coming(self.root, DAY)
        self.assertEqual((waiting["on"], waiting["title"]), (soon, "明早去湖边，带上地图"))
        self.assertEqual(notes.coming(self.root, soon), [])
        focus = briefing.highlights(self.root, {"day": soon, "today": soon, "time": "12:00", "rows": []})
        item, = focus["items"]
        self.assertEqual((item["title"], item["kind"], item["days"]), ("明早去湖边，带上地图", "do", 1))
        self.assertEqual((item["from"][0]["key"], item["from"][0]["id"]), ("chat", self.chat))
        # Left alone it is unfinished business the next day, like anything else.
        self.assertEqual(self.on_the_page(agenda.shift(soon, 1)), {"carry": ["明早去湖边，带上地图"]})

    def test_early_in_the_morning_a_date_is_not_hidden_behind_yesterday(self):
        before = agenda.shift(DAY, -1)
        with agenda.connection(self.root, write=True) as db:
            agenda.remember(db, {"id": "new", "kind": "do", "title": "昨天的事"}, before, [{"day": before, "key": "mail"}])
        rows = [{"key": "mail", "label": "邮件", "state": "waiting"}]
        issue = {"day": DAY, "today": DAY, "time": "06:00", "rows": rows}
        feed = SimpleNamespace(edition=lambda day="": {**issue, "day": day})
        document = {"items": [{"id": "x"}]}
        with patch.object(briefing, "load", return_value=document):
            self.assertEqual(briefing.with_highlights(self.root, feed, issue)["focus"]["status"], "recap")
            self.save([self.note(remind={"on": DAY, "title": "今天去湖边"})])
            focus = briefing.with_highlights(self.root, feed, issue)["focus"]
        self.assertEqual([v["title"] for v in focus["items"]], ["今天去湖边"])
        self.assertEqual([v["title"] for v in focus["carry"]], ["昨天的事"])

    def test_a_new_wording_keeps_the_reminder_and_what_the_reader_did_with_it(self):
        soon = agenda.shift(DAY, 2)
        self.save([self.note("周四交表", "表格", remind={"on": soon, "title": "周四前交表"})])
        first = self.item()["id"]
        # Nothing is said about the reminder, so it stays as it was.
        self.save([self.note("周四交表，要两份", "表格", replaces=self.kept()[0]["id"])], now=LATER)
        self.assertEqual((self.item()["id"], self.on_the_page(soon)), (first, {"items": ["周四前交表"]}))
        # Done, put off or muted on the page: later wordings do not bring it back that day.
        on_day = LATER + dt.timedelta(days=2)
        for n, (action, shown) in enumerate((("later", "later"), ("done", "handled"), ("mute", "handled"))):
            agenda.mark(self.root, first, action, day=soon, now=on_day)
            again = {"on": soon, "title": f"交表，第 {n} 版说明"}
            for extra in ({}, {"remind": again}):
                text = f"周四交表，要两份，第 {n} 种写法{'，附提醒' if extra else ''}"
                self.save([self.note(text, "表格", replaces=self.kept()[0]["id"], distinct=True, **extra)], now=on_day)
                self.assertEqual(self.item()["id"], first)
                self.assertEqual(list(self.on_the_page(soon)), [shown], action)
            agenda.mark(self.root, first, "undo", day=soon, now=on_day)
        # Only a date that really moved is news, and that has to be said.
        agenda.mark(self.root, first, "done", day=soon, now=on_day)
        moved = {"on": agenda.shift(soon, 3), "title": "表格延到下周一前交"}
        self.save([self.note("延到下周一交", "表格", replaces=self.kept()[0]["id"], remind=moved, moved=True)], now=on_day)
        self.assertEqual([(v["on"], v["title"]) for v in notes.coming(self.root, soon)], [(moved["on"], "表格延到下周一前交")])
        # One item throughout. The old "done" can no longer be taken back next to the new date.
        self.assertEqual((self.item()["id"], self.on_the_page(soon)), (first, {"later": ["表格延到下周一前交"]}))
        with self.assertRaisesRegex(ValueError, "没有可撤销"):
            agenda.mark(self.root, first, "undo", day=soon, now=on_day)
        self.assertEqual(self.on_the_page(moved["on"]), {"items": ["表格延到下周一前交"]})

    def test_new_words_bring_their_own_evidence_and_an_abandoned_date_stays_quiet(self):
        self.save([self.note("周六去湖边", refs={"groups": "社团计划周六去海边"}, remind={"on": DAY, "title": "带上湖边地图"})])
        far, near = agenda.shift(DAY, 11), agenda.shift(DAY, 1)
        for text, on in (("改到十一天后去", far), ("又提前到明天去", near)):
            self.save([self.note(text, replaces=self.kept()[0]["id"], remind={"on": on, "title": text})])
        focus = briefing.highlights(self.root, {"day": DAY, "today": DAY, "time": "12:00", "rows": []})
        self.assertEqual({p["key"] for p in focus["later"][0]["from"]}, {"chat"})
        self.assertEqual(self.on_the_page(near), {"items": ["又提前到明天去"]})
        self.assertEqual(self.on_the_page(far), {})

    def test_sorting_the_reports_shows_nothing_from_conversations(self):
        self.save([self.note(remind={"on": DAY, "title": "带上湖边地图"}),
                   self.note("书单今晚交", "读书会", refs={"groups": "今晚八点前把推荐的书发给管理员"}, remind={"on": DAY, "title": "今晚交书单"})])
        issue = {"day": DAY, "today": DAY, "time": "12:00", "rows": []}
        self.assertEqual([v["title"] for v in briefing.read(self.root, issue)["open"]], ["今晚交书单"])
        agenda.mark(self.root, next(k for k, v in self.items().items() if "地图" in v["title"]), "mute", day=DAY, now=NOW)
        self.assertNotIn("湖边地图", str(briefing.read(self.root, issue)))

    def test_a_moved_date_takes_its_reminder_along(self):
        first, second = agenda.shift(DAY, 1), agenda.shift(DAY, 3)
        self.save([self.note("周二交表", "表格", remind={"on": first, "title": "交表"})])
        def move(text, on, title, now):
            self.save([self.note(text, "表格", replaces=self.kept()[0]["id"], remind={"on": on, "title": title})], now=now)
        move("改到周四交表", second, "交表，改到今天", LATER)
        self.assertEqual([r["on"] for r in notes.coming(self.root, DAY)], [second])
        self.assertEqual((self.on_the_page(first), self.on_the_page(second)), ({}, {"items": ["交表，改到今天"]}))
        # Already on the page when it moves again. It steps aside and returns on the new day.
        third = agenda.shift(second, 2)
        move("又改到周六交表", third, "周六交表", LATER + dt.timedelta(days=3))
        self.assertEqual(self.on_the_page(second), {"later": ["周六交表"]})
        self.assertEqual((self.on_the_page(agenda.shift(second, 1)), self.on_the_page(third)), ({}, {"items": ["周六交表"]}))
        self.assertEqual([r["on"] for r in notes.coming(self.root, second)], [third])
        # And forward again. The nearer date has to win.
        fourth = agenda.shift(second, 1)
        move("提前到周五交表", fourth, "周五交表", LATER + dt.timedelta(days=3, minutes=5))
        self.assertEqual([r["on"] for r in notes.coming(self.root, second)], [fourth])
        self.assertEqual(self.on_the_page(fourth), {"items": ["周五交表"]})
        # Today after all.
        move("今天就要交表", second, "今天交表", LATER + dt.timedelta(days=3, minutes=9))
        self.assertEqual(self.on_the_page(second), {"items": ["今天交表"]})

    def test_new_words_show_even_if_the_days_file_has_the_old_ones(self):
        self.save([self.note(remind={"on": DAY, "title": "去湖边"})])
        uid = self.item()["id"]
        mail = {"key": "mail", "label": "邮件", "state": "ready", "body": "周三见面时间不变，请带上借书证。"}
        issue = {"day": DAY, "today": DAY, "time": "12:00", "rows": [mail]}
        entry = {"id": uid, "kind": "do", "title": "去湖边，带借书证", "detail": "", "refs": {"mail": "请带上借书证"}}
        briefing.save(self.root, issue, {"day": DAY, "edition": briefing.edition_id(issue), "items": [entry]})
        self.save([self.note("改去图书馆", replaces=self.kept()[0]["id"], remind={"on": DAY, "title": "去图书馆，不去湖边了"})], now=LATER)
        self.assertEqual(self.on_the_page(DAY, rows=[mail]), {"items": ["去图书馆，不去湖边了"]})
        # Looking back later, the page of that day still says what it said.
        focus = briefing.highlights(self.root, {**issue, "today": agenda.shift(DAY, 3)})
        self.assertEqual([v["title"] for v in focus["items"]], ["去湖边，带借书证"])

    def test_a_reminder_that_fell_off_the_page_can_be_raised_again(self):
        self.save([self.note("周二交表", "表格", remind={"on": DAY, "title": "交表"})])
        much_later = LATER + dt.timedelta(days=9)
        day = agenda.shift(DAY, 9)
        self.assertEqual(self.on_the_page(day), {})
        self.save([self.note("表还没交，对方来催了", "表格", replaces=self.kept()[0]["id"],
                             remind={"on": day, "title": "对方来催表格了"})], now=much_later)
        self.assertEqual(self.on_the_page(day), {"items": ["对方来催表格了"]})

    def test_a_reminder_ends_when_the_line_says_so(self):
        soon = agenda.shift(DAY, 1)
        for ending in ({"add": [self.note("已经交了", "表格", remind=None)]}, {"drop": [{"why": "已经交了"}]}):
            self.save([self.note("周二交表", "表格", remind={"on": DAY, "title": "交表" + str(len(ending))}, distinct=True)])
            row = self.kept()[0]
            for entry in ending.get("add", []):
                entry["replaces"] = row["id"]
            for entry in ending.get("drop", []):
                entry["id"] = row["id"]
            uid = self.item()["id"]
            self.save(ending.get("add", []), ending.get("drop", []), now=LATER)
            # It says why, and can be taken back on the page like any other finished item.
            done = self.items()[uid]
            self.assertEqual((done["state"], done["by"], done["reason"]), ("done", "report", "已经交了"))
            agenda.mark(self.root, uid, "undo", day=DAY, now=LATER)
            self.assertEqual(self.items()[uid]["state"], "open")
            agenda.mark(self.root, uid, "mute", day=DAY, now=LATER)
            for row in self.kept():
                self.save(drop=[{"id": row["id"], "why": "清掉"}], now=LATER)
        self.assertEqual(notes.coming(self.root, DAY), [], soon)

    def test_merging_lines_never_guesses_between_two_dates(self):
        days = [agenda.shift(DAY, n) for n in (1, 4)]
        self.save([self.note("周二交表", "表格", remind={"on": days[0], "title": "交第一份表"}),
                   self.note("周五交照片", "表格", remind={"on": days[1], "title": "交照片"})])
        ids = [r["id"] for r in self.kept()]
        with self.assertRaisesRegex(ValueError, "各有提醒：「交第一份表」、「交照片」"):
            self.save([self.note("周二交表，周五交照片", "表格", replaces=ids)], now=LATER)
        self.assertEqual(len(notes.coming(self.root, DAY)), 2)
        both = {"on": days[0], "title": "周二交表，周五交照片"}
        self.save([self.note("周二交表，周五交照片", "表格", replaces=ids, remind=both)], now=LATER)
        self.assertEqual([r["title"] for r in notes.coming(self.root, DAY)], ["周二交表，周五交照片"])

    def test_a_reminder_does_not_repeat_what_the_page_already_has(self):
        with agenda.connection(self.root, write=True) as db:
            uid, _ = agenda.remember(db, {"id": "new", "kind": "do", "title": "周二前交表"}, DAY, [{"day": DAY, "key": "mail"}])
        again = self.note("表格要两份", "表格", remind={"on": agenda.shift(DAY, 1), "title": "周二前交表！"})
        for state in ("已经在提醒", "用户已经处理过"):
            with self.assertRaisesRegex(ValueError, state):
                self.save([again], now=LATER)
            if state == "已经在提醒":
                agenda.mark(self.root, uid, "done", day=DAY, now=LATER)
        self.assertEqual(self.kept(), [])
        self.save([{**again, "distinct": True}], now=LATER)

    def test_a_reminder_can_be_rewritten_by_the_morning_run_like_any_item(self):
        self.save([self.note(remind={"on": DAY, "title": "去湖边"})])
        uid = self.item()["id"]
        with agenda.connection(self.root, write=True) as db:
            entry = {"id": uid, "kind": "do", "title": "去湖边，改走北门", "detail": "", "until": ""}
            agenda.remember(db, entry, DAY, [{"day": DAY, "key": "groups"}], previous=agenda.records(db)[uid])
        # Where it came from is not lost.
        origin = self.items()[uid]["origin"]
        self.assertEqual([(p["key"], p.get("id")) for p in origin], [("chat", self.chat), ("groups", None)])
        self.assertIn("对话「", inbox_tools._entry({"title": "去湖边", "from": origin})["sources"][0])

    def test_reminders_refuse_the_past(self):
        for remind, words in (
            ({"on": agenda.shift(DAY, -1), "title": "晚了"}, "过去"), ({"on": "下周", "title": "晚了"}, ""),
            ({"on": DAY, "title": "一" * 25}, "最多 24"), ({"on": DAY, "title": "晚了", "until": DAY + " 01:00"}, "早于"),
            ({"title": "没有日子"}, "日子"), ({}, "日子"), ("明天", "对象"),
            ({"on": DAY, "title": "去湖边", "detail": "报名 www.example.org"}, "链接"),
        ):
            with self.assertRaisesRegex(ValueError, words):
                self.save([self.note(remind=remind)])
        self.assertEqual((self.kept(), self.items()), ([], {}))

    def test_reading_covers_every_conversation_once(self):
        found = notes.read(self.root, self.library, self.reach, NOW)
        by_id = {c["id"]: c for c in found["conversations"]}
        self.assertNotIn("project", by_id[self.chat])
        self.assertIn(CLUE, by_id[self.chat]["answers"][0]["body"])
        self.assertEqual({c.get("project") for c in found["conversations"]}, {None, "图书"})
        self.assertNotRegex(json.dumps(found, ensure_ascii=False), "workspace|" + as_shown(self.home))
        # Saving, even with nothing to change, moves the starting point to what was read.
        self.save()
        self.assertEqual(notes.read(self.root, self.library, self.reach, LATER)["conversations"], [])
        writer(self.home, "plain", int(NOW.timestamp()) + 60, "后来改到周日去湖边。", 7)
        again = notes.read(self.root, self.library, self.reach, LATER)["conversations"]
        self.assertEqual([len(c["answers"]) for c in again], [1])
        for until in (NOW - dt.timedelta(days=9), NOW + dt.timedelta(minutes=1), "昨天"):
            with self.assertRaisesRegex(ValueError, "until"):
                self.save(until=str(until))

    def test_a_source_that_could_not_be_opened_is_read_again_next_time(self):
        self.save()
        said = NOW + dt.timedelta(hours=1)
        writer(self.home, "plain", int(said.timestamp()), "改到周日去湖边。", 7)
        history = next((self.home / ".codex").glob("thread_history_*.sqlite"))
        aside = history.with_suffix(".aside")
        history.rename(aside)
        broken = notes.read(self.root, self.library, self.reach, said + dt.timedelta(hours=1))
        self.assertEqual((broken["unavailable"], broken["conversations"]), (["Codex"], []))
        self.save(now=said + dt.timedelta(hours=1), until=broken["until"])
        aside.rename(history)
        again = notes.read(self.root, self.library, self.reach, said + dt.timedelta(hours=7))
        self.assertIn("改到周日去湖边", str(again["conversations"]))
        self.assertNotIn("unavailable", again)
        # A transcript that cannot be opened while listing is not the same as one that is not there.
        with patch.object(local, "_claude_info", side_effect=OSError):
            hidden = notes.read(self.root, self.library, self.reach, said + dt.timedelta(hours=7))
        self.assertEqual(hidden["unavailable"], ["Claude Code"])
        self.assertLess(hidden["until"], again["until"])
        # The same goes for a single conversation, and for the projects read just before.
        with patch.object(local, "codex_answers", side_effect=OSError), patch.object(local, "_t3_answers", side_effect=OSError):
            for found in (notes.read(self.root, self.library, self.reach, said + dt.timedelta(hours=7)),
                          progress.read(self.root, self.library, self.reach, said + dt.timedelta(hours=7))):
                self.assertLess(found["until"], (said + dt.timedelta(hours=7)).isoformat())

    def test_a_store_from_the_running_app_still_opens(self):
        with agenda.connection(self.root, write=True) as db:
            db.execute("DROP TABLE notes")
            db.execute("DROP TABLE marks")
            version = db.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual((notes.current(self.root), notes.coming(self.root, DAY)), ([], []))
        self.assertEqual(notes.read(self.root, self.library, self.reach, NOW)["notes"], [])
        self.save([self.note()])
        with agenda.connection(self.root) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], version)

    def test_a_question_finds_a_line_without_the_exact_words(self):
        self.save([self.note("计划 12 月 25 日开课", "陶艺班"), self.note("地图放在书架第二层", "散步路线")])
        rows = self.kept()
        for query, text in (("陶艺班 开课", "12 月 25 日"), ("我什么时候开课陶艺班", "12 月 25 日"), ("地图", "书架")):
            self.assertIn(text, notes.match(rows, query)[0]["text"], query)
        part, = notes.match(rows, "地图 天气")
        self.assertEqual((part["subject"], part["missing"]), ("散步路线", ["天气"]))
        self.assertNotIn("missing", notes.match(rows, "地图 书架")[0])
        self.assertEqual(notes.match(rows, "租房合同"), [])
        # Quotation marks ask for the phrase itself.
        self.assertEqual(notes.match(rows, "“地图 第二层”"), [])
        self.assertEqual(len(notes.match(rows, "「书架第二层」")), 1)


class Newer(Vault):
    """A page that has fallen behind says so on every way in."""

    def setUp(self):
        super().setUp()
        self.library.read.side_effect = lambda page: {"vault_path": page, "next_step": "核对书目", "body": "旧"}
        self.library.resume.side_effect = lambda project, as_of=None: {
            "vault_path": "wiki/concepts/book.md", "next_step": "核对书目", "as_of": as_of}
        self.library.search.return_value = {"notice": "", "results": [
            {"vault_path": "wiki/concepts/book.md", "title": "图书", "role": "project", "date": "2026-12-18",
             "snippet": "在整理。", "status": "active", "partial": False}]}
        self.tools = inbox_tools.InboxTools(self.root, self.library, self.reach)

    def ways(self):
        return {
            "read_page": self.tools.read_page("wiki/concepts/book.md"), "resume": self.tools.resume("book"),
            "home": self.tools.home_page()["projects"][0], "search": self.tools.search("图书")["pages"][0],
        }

    def test_every_way_to_a_project_page_carries_what_came_later(self):
        for name, result in self.ways().items():
            self.assertNotIn("newer", result, name)
        progress.save(self.root, self.library, self.reach, {
            "day": DAY, "until": NOW.isoformat(), "projects": [self.entry()]}, NOW)
        for name, result in self.ways().items():
            self.assertEqual((result["newer"]["next"], result["newer"]["day"]), ("核对湖边地图", DAY), name)
            self.assertIn("以这里为准", result["newer"]["note"], name)
        self.assertEqual(list(self.tools.read_page("wiki/concepts/book.md"))[0], "newer")
        self.assertNotIn("newer", self.tools.read_page("wiki/topics/other.md"))
        # Looking back at a date must not leak what was learned afterwards.
        self.assertNotIn("newer", self.tools.resume("book", "2026-12-19"))
        self.assertEqual(self.tools.search("地图")["notes"][0]["next"], "核对湖边地图")

    def test_within_one_day_the_later_edit_wins(self):
        page = {**self.library.home()["projects"][0], "updated": DAY, "next_step": "报名已完成"}
        self.library.home.return_value = {"projects": [page]}
        progress.save(self.root, self.library, self.reach, {
            "day": DAY, "until": NOW.isoformat(), "projects": [self.entry()]}, NOW)
        for minutes, step in ((-30, "核对湖边地图"), (30, "报名已完成")):
            when = (NOW + dt.timedelta(minutes=minutes)).timestamp()
            os.utime(self.page, (when, when))
            self.assertEqual(progress.brief(self.root, self.library, self.reach)[0]["next"], step)
            self.assertEqual(self.current()[0]["next"], step)
            self.assertEqual("newer" in self.ways()["read_page"], minutes < 0)

    def test_progress_saved_while_a_source_was_down_still_counts_as_new(self):
        page = {**self.library.home()["projects"][0], "updated": DAY, "next_step": "等报名通知"}
        self.library.home.return_value = {"projects": [page]}
        edited = (NOW - dt.timedelta(minutes=30)).timestamp()
        os.utime(self.page, (edited, edited))
        t3 = self.t3.with_suffix(".aside")
        self.t3.rename(t3)
        now = NOW + dt.timedelta(minutes=1)
        writer(self.home, "plain", int(NOW.timestamp()) + 30, "报名已经完成，等着分组。", 9)
        with closing(sqlite3.connect(self.codex)) as db, db:
            db.execute("UPDATE threads SET cwd=?", (str(self.home / "Books"),))
        found = progress.read(self.root, self.library, self.reach, now)
        self.assertEqual(found["unavailable"], ["T3"])
        uid = next(c["id"] for c in found["projects"][0]["conversations"] if c["via"] == "Codex")
        entry = {"project": "book", "progress": "报名已完成", "next": "等分组", "outdated": True, "refs": {uid: "报名已经完成"}}
        progress.save(self.root, self.library, self.reach, {"day": DAY, "until": found["until"], "projects": [entry]}, now)
        self.assertEqual(progress.brief(self.root, self.library, self.reach)[0]["next"], "等分组")
        # What T3 had to say in that time is still to be read.
        t3.rename(self.t3)
        again = progress.read(self.root, self.library, self.reach, now + dt.timedelta(hours=6))
        self.assertIn("T3", {c["via"] for c in again["projects"][0]["conversations"]})

    def test_an_edit_after_adopting_beats_what_was_adopted(self):
        progress.save(self.root, self.library, self.reach, {
            "day": DAY, "until": NOW.isoformat(), "projects": [self.entry()]}, NOW)
        token = progress.adopt(self.root, self.library, "book", DAY)["token"]
        progress.adopt(self.root, self.library, "book", DAY, token=token)
        page = {**self.library.home()["projects"][0], "updated": DAY, "next_step": "核对湖边地图"}
        self.library.home.return_value = {"projects": [page]}
        self.assertEqual(self.current()[0]["progress"], "已规划路线")
        self.assertTrue(self.current()[0]["adopted"])
        self.assertIn("已经写进这一页", self.ways()["resume"]["newer"]["note"])
        # Written by hand a little later the same day.
        page["next_step"] = "报名已完成"
        later = os.stat(self.page).st_mtime + 600
        os.utime(self.page, (later, later))
        self.assertEqual(self.current()[0]["next"], "报名已完成")
        self.assertNotIn("newer", self.ways()["resume"])

    def test_the_command_line_says_so_too(self):
        progress.save(self.root, self.library, self.reach, {
            "day": DAY, "until": NOW.isoformat(), "projects": [self.entry()]}, NOW)
        page = {"vault_path": "wiki/concepts/book.md", "title": "图书"}
        place = SimpleNamespace(
            vault_root=self.root, library=self.library, search=lambda **_: {"results": [page, {"vault_path": "wiki/a.md"}]})
        self.library.home.return_value = {"projects": [{**self.library.home()["projects"][0], **page}]}
        fields = dict.fromkeys(("query", "limit", "room", "note_type", "status", "max_distance", "role", "as_of"))
        def run(command, **more):
            return adapter.execute_cli_command(place, SimpleNamespace(command=command, **{**fields, **more}))
        results = run("search")["results"]
        self.assertEqual([("newer" in r) for r in results], [True, False])
        for found in (run("home")["projects"][0], run("read", page=page["vault_path"]), run("resume", project="book")):
            self.assertEqual(found["newer"]["next"], "核对湖边地图")
        self.assertNotIn("newer", run("resume", project="book", as_of="2026-12-19"))

    def test_an_unfinished_registration_does_not_break_the_opening(self):
        self.config.write_text(json.dumps({"book": []}))
        page = {**self.library.home()["projects"][0], "date": "", "updated": ""}
        self.library.home.return_value = {"projects": [page]}
        self.assertIn("- 图书（日期不详）", self.tools.opening())

    def test_a_page_edited_since_is_the_newer_word(self):
        progress.save(self.root, self.library, self.reach, {
            "day": DAY, "until": NOW.isoformat(), "projects": [self.entry()]}, NOW)
        page = {**self.library.home()["projects"][0], "updated": agenda.shift(DAY, 1), "next_step": "写目录"}
        self.library.home.return_value = {"projects": [page]}
        for name, result in self.ways().items():
            self.assertNotIn("newer", result, name)
        self.assertEqual(progress.brief(self.root, self.library, self.reach)[0]["next"], "写目录")


if __name__ == "__main__":
    unittest.main()
