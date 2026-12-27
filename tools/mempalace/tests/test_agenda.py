"""Synthetic daily editions. No user profile, vault or network access."""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agenda
import briefing
from local_answers import LOCAL

DAY = "2026-05-01"
QUOTE = "借书手续已经办完"
REPORT = {"key": "mail", "label": "邮件", "body": QUOTE + "，需要核对清单。", "state": "ready"}


def new(title="核对图书清单", **changes):
    return {"id": "new", "kind": "check", "title": title, "detail": "",
            "refs": {"mail": QUOTE}, **changes}


class Agenda(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.today = DAY
        self.rows = [REPORT.copy()]

    def edition(self, day=""):
        return {"day": day or self.today, "today": self.today, "time": "13:00", "rows": self.rows}

    def draft(self, items, settled=None):
        return {"day": self.today, "edition": briefing.edition_id(self.edition()),
                "items": items, "settled": settled or []}

    def save(self, *items, settled=None):
        return briefing.save(self.root, self.edition(), self.draft(list(items), settled))

    def read(self):
        return briefing.read(self.root, self.edition())

    def focus(self, day=""):
        return briefing.highlights(self.root, self.edition(day))

    def mark(self, uid, action):
        return briefing.mark(self.root, self, self.today, uid, action)

    def create(self, **changes):
        self.save(new(**changes))
        return self.focus()["items"][0]["id"]

    def test_done_survives_refresh_revision_reruns_and_time(self):
        uid = self.create()
        self.assertRegex(uid, "^[a-f0-9]{12}$")
        self.assertEqual(self.mark(uid, "done")["status"], "done")
        self.assertFalse(self.focus()["items"])
        self.rows[0]["body"] += "\n## 优先处理\n- **核对图书清单**：重新确认借阅时间。"
        self.assertTrue(self.focus()["handled"][0]["recheck"])
        self.save()
        self.assertFalse(self.focus()["items"])
        with self.assertRaisesRegex(ValueError, uid + ".*核对图书清单"):
            self.save(new("核对 图书清单！"))
        self.save(new(id=uid))
        self.assertFalse(self.read()["open"])
        self.assertEqual(self.mark(uid, "undo")["items"][0]["id"], uid)
        self.mark(uid, "done")
        for offset in (1, 8, 40):
            self.today = agenda.shift(DAY, offset)
            self.save(new(id=uid))
            self.assertFalse(self.focus()["items"] + self.focus()["carry"])
            self.assertEqual(bool(self.read()["closed"]), offset <= 30)
        self.assertEqual(self.focus(DAY)["handled"][0]["state"], "done")
        with self.assertRaisesRegex(ValueError, "今天"):
            briefing.mark(self.root, self, DAY, uid, "undo")

    def test_reopen_requires_explicit_flag_and_current_evidence(self):
        uid = self.create()
        self.mark(uid, "done")
        self.save(new(id=uid, reopen=True, refs={}))
        self.assertFalse(self.focus()["items"])
        self.save(new(id=uid, reopen=True))
        self.assertEqual(self.focus()["items"][0]["id"], uid)
        self.mark(uid, "mute")
        self.today = agenda.shift(DAY, 40)
        self.save(new(id=uid, reopen=True))
        self.assertFalse(self.focus()["items"])
        self.assertEqual(self.read()["closed"][0]["state"], "muted")
        with self.assertRaisesRegex(ValueError, uid):
            self.save(new())

    def test_later_and_badge_exclude_recap_and_expired_carry(self):
        uid = self.create()
        self.assertEqual(briefing.badge(self.root, self), 1)
        self.mark(uid, "later")
        self.assertFalse(self.read()["open"])
        self.assertEqual(briefing.badge(self.root, self), 0)
        self.save(new(id=uid))
        self.assertEqual(self.focus()["later"][0]["id"], uid)
        self.today = agenda.shift(DAY, 1)
        # "Tomorrow" has come, before any report has. It counts and is not hidden behind yesterday.
        self.rows = []
        self.assertEqual(briefing.badge(self.root, self), 1)
        self.assertEqual(briefing.with_highlights(self.root, self, self.edition())["focus"]["carry"][0]["id"], uid)
        self.rows = [REPORT.copy()]
        self.assertEqual(self.focus()["carry"][0]["id"], uid)
        self.assertEqual(briefing.badge(self.root, self), 1)
        self.save(new(id=uid, refs={}, until=self.today + " 17:00"))
        self.today = agenda.shift(DAY, 2)
        self.assertFalse(self.focus()["carry"])

    def test_stale_editor_and_concurrent_writers(self):
        uid = self.create()
        old = self.read()
        draft = self.draft([new(id=old["open"][0]["id"])])
        with ThreadPoolExecutor(max_workers=2) as pool:
            for action, group in (("later", "later"), ("mute", "handled"), ("done", "handled")):
                pool.submit(self.mark, uid, action).result()
                briefing.save(self.root, self.edition(), draft)
                self.assertFalse(self.focus()["items"])
                self.assertEqual(self.focus()[group][0]["id"], uid)
                self.mark(uid, "undo")
            tasks = [pool.submit(self.save, new(t)) for t in ("约好时间", "购买信封")]
            self.assertEqual([f.result() for f in tasks], [1, 1])
        self.assertEqual(len(briefing.load(self.root, DAY)["items"]), 3)

    def test_merge_and_consecutive_days_and_origin_limit(self):
        self.save(*(new(t) for t in ("复习", "打球", "买菜", "续借", "交表")))
        morning = self.read()["open"]
        self.save(*(new(r["title"], id=r["id"], refs={}) for r in morning[:3]))
        self.assertEqual(len(self.focus()["items"]), 5)
        uid = morning[0]["id"]
        for offset in (1, 2, 4):
            self.today = agenda.shift(DAY, offset)
            self.save(new(id=uid, refs={}))
            row = self.focus()["items"][0]
            self.assertEqual(row["days"], {1: 2, 2: 3, 4: 1}[offset])
            self.assertEqual(row["from"], [{"day": DAY, "key": "mail"}])
        for offset in range(5, 15):
            self.today = agenda.shift(DAY, offset)
            self.save(new(id=uid))
            self.save(new(id=uid))
        self.assertFalse(self.focus()["carry"])
        with agenda.connection(self.root) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
            origin = agenda.records(db)[uid]["origin"]
            self.assertEqual(len(origin), 8)
            self.assertEqual(origin[0]["day"], agenda.shift(DAY, 7))
        folder = self.root / ".second-brain"
        if os.name == "nt":
            return  # Windows keeps no such bits.
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual((folder / "agenda.sqlite3").stat().st_mode & 0o777, 0o600)

    def test_old_snapshot_and_empty_snapshot(self):
        self.assertEqual(self.focus()["status"], "pending")
        path = briefing.location(self.root, DAY)
        path.parent.mkdir(parents=True)
        item = {"kind": "do", "title": "甲" * 48, "detail": "乙" * 150, "sources": ["mail"]}
        path.write_text(json.dumps({"day": DAY, "written": DAY + " 09:00", "items": [item],
                                    "revisions": briefing.revisions(self.edition())}))
        uid = self.focus()["items"][0]["id"]
        self.assertEqual(uid, briefing.load(self.root, DAY)["items"][0]["id"])
        self.assertFalse(self.mark(uid, "done")["items"])
        self.save()
        self.assertEqual(self.focus()["handled"][0]["id"], uid)
        self.today = agenda.shift(DAY, 1)
        self.save()
        self.assertEqual(self.focus()["status"], "clear")
        self.assertEqual(briefing.load(self.root, self.today)["format"], 2)
        self.rows = []
        with self.assertRaises(ValueError):
            self.save()

    def test_width_count_and_duplicate_feedback(self):
        self.save(new("甲" * 23 + "AB", detail="a" * 98 + "，"))
        for entry, error in ((new("甲" * 23 + "ABC"), "title.*24"),
                             (new("图书", detail="a" * 99 + "中"), "detail.*50")):
            with self.assertRaisesRegex(ValueError, error):
                self.save(entry)
        with self.assertRaisesRegex(ValueError, "5"):
            self.save(*(new(t) for t in "甲乙丙丁戊己"))
        with self.assertRaisesRegex(ValueError, "6"):
            self.save(*(new(t, kind="watch") for t in "甲乙丙丁戊己庚"))
        uid = self.read()["open"][0]["id"]
        with self.assertRaisesRegex(ValueError, uid + ".*distinct"):
            self.save(new("甲" * 22 + "AB"))
        self.save(new("甲" * 22 + "AB", distinct=True))
        self.assertEqual(len(self.focus()["items"]), 2)

    def test_report_settlement_has_evidence_and_is_undoable(self):
        uid = self.create()
        for refs in ({}, {"mail": "不在正文里的引文"}, {"mail": "手续"}):
            with self.assertRaises(ValueError):
                self.save(settled=[{"id": uid, "refs": refs}])
        self.today = agenda.shift(DAY, 1)
        self.save(settled=[{"id": uid, "refs": {"mail": QUOTE}}])
        item = self.focus()["handled"][0]
        self.assertEqual((item["by"], item["reason"]), ("report", QUOTE))
        self.assertEqual(briefing.status(self.root, self.edition())["handled"], 1)
        self.assertEqual(self.mark(uid, "undo")["items"][0]["state"], "open")

    def test_source_state_and_late_arrivals(self):
        self.create()
        for state, since in (("stale", DAY), ("stale", "2026-04-29"), ("warning", "")):
            self.rows[0].update(state=state, since=since)
            self.assertFalse(briefing.status(self.root, self.edition())["current"])
            self.assertTrue(self.focus()["items"][0]["recheck"])
            self.save(new(id=self.read()["open"][0]["id"]))
            self.assertTrue(briefing.status(self.root, self.edition())["current"])
        self.rows.append({"key": "groups", "label": "群", "state": "ready",
                          "body": "## 要你处理的事\n- **约好地点**：周五出发。"})
        excerpt = next(e for e in self.focus()["items"] if e["excerpt"])
        self.mark(excerpt["id"], "done")
        self.rows[1]["body"] += "请准时。"
        self.assertFalse(any(e["excerpt"] for e in self.focus()["items"]))
        self.save()
        self.assertEqual(self.focus()["handled"][0]["id"], excerpt["id"])

    def test_unreviewed_excerpt_and_repeated_click(self):
        self.rows[0]["body"] = "## 优先处理\n- **确认时间**：本周五前办完。"
        uid = self.focus()["items"][0]["id"]
        self.mark(uid, "done")
        self.mark(uid, "done")
        self.assertEqual(self.mark(uid, "undo")["items"][0]["id"], uid)
        self.mark(uid, "mute")
        self.today = agenda.shift(DAY, 1)
        self.assertFalse(self.focus()["items"])
        with self.assertRaisesRegex(ValueError, uid):
            self.save(new("确认时间", refs={"mail": "本周五前"}))

    def test_edited_snoozed_excerpt_does_not_reappear(self):
        self.rows[0]["body"] = "## 优先处理\n- **借阅申请**：今天去办。"
        uid = self.focus()["items"][0]["id"]
        self.mark(uid, "later")
        self.rows[0]["body"] += "带上学生证。"
        self.assertFalse(self.focus()["items"])
        self.assertEqual(self.focus()["later"][0]["id"], uid)
        self.today = agenda.shift(DAY, 1)
        self.assertEqual([e["id"] for e in self.focus()["carry"]], [uid])
        self.assertFalse(self.focus()["items"])

    def test_disappearing_source_cannot_become_a_new_arrival(self):
        uid = self.create()
        self.mark(uid, "done")
        self.rows = [{"key": "groups", "state": "ready", "body": "没有其它事。"}]
        self.save()
        self.rows.append({**REPORT, "body": "## 优先处理\n- **清单**：核对图书清单。"})
        self.assertFalse(self.focus()["items"])
        self.assertTrue(self.focus()["handled"][0]["recheck"])

    def test_interrupted_publication_keeps_state_and_can_be_retried(self):
        uid = self.create()
        self.mark(uid, "done")
        with patch.object(briefing, "install_file", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.save(new("散步"))
        self.assertEqual(self.focus()["items"][0]["title"], "散步")
        self.assertEqual(self.focus()["handled"][0]["id"], uid)
        self.save()
        self.assertEqual(len(json.loads(briefing.location(self.root, DAY).read_bytes())["items"]), 2)

    def test_waiting_days_start_over_when_something_finished_comes_back(self):
        uid = self.create()
        self.today = agenda.shift(DAY, 1)
        self.save(new(id=uid))
        self.assertEqual(self.focus()["items"][0]["days"], 2)
        self.mark(uid, "done")
        self.today = agenda.shift(DAY, 2)
        self.save(new(id=uid, reopen=True))
        self.assertEqual(self.focus()["items"][0]["days"], 1)
        self.today = agenda.shift(DAY, 3)
        self.save(new(id=uid))
        self.assertEqual(self.focus()["items"][0]["days"], 2)

    def test_undo_takes_back_only_the_decision_it_was_shown(self):
        uid = self.create()
        first = briefing.mark(self.root, self, self.today, uid, "later")["later"][0]["action"]
        second = briefing.mark(self.root, self, self.today, uid, "done")["handled"][0]["action"]
        self.assertNotEqual(first, second)
        with self.assertRaisesRegex(ValueError, "别处改过"):
            briefing.mark(self.root, self, self.today, uid, "undo", first)
        self.assertEqual(self.focus()["handled"][0]["id"], uid)
        focus = briefing.mark(self.root, self, self.today, uid, "undo", second)
        self.assertEqual((focus["handled"], focus["later"][0]["action"]), ([], first))

    def test_rewriting_an_old_file_does_not_turn_every_line_into_unfinished_work(self):
        path = briefing.location(self.root, DAY)
        path.parent.mkdir(parents=True)
        items = [{"kind": "do", "title": t, "detail": "说明", "sources": ["mail"]} for t in ("甲事", "乙事", "丙事")]
        path.write_text(json.dumps({"day": DAY, "written": DAY + " 09:00", "items": items,
                                    "revisions": briefing.revisions(self.edition())}))
        one, two, _ = [v["id"] for v in self.read()["open"]]
        self.mark(two, "done")
        self.save(new("甲事改短了", id=one))
        focus = self.focus()
        self.assertEqual([v["title"] for v in focus["items"]], ["甲事改短了"])
        self.assertEqual([v["id"] for v in focus["handled"]], [two])
        self.today = agenda.shift(DAY, 1)
        self.assertEqual([v["id"] for v in self.focus()["carry"]], [one])

    def test_a_settled_line_from_an_old_file_is_recorded(self):
        path = briefing.location(self.root, DAY)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"day": DAY, "written": DAY + " 09:00", "revisions": {},
                                    "items": [{"kind": "do", "title": "借书", "detail": "说明", "sources": ["mail"]}]}))
        uid = self.read()["open"][0]["id"]
        self.save(settled=[{"id": uid, "refs": {"mail": QUOTE}}])
        self.assertEqual(self.focus()["handled"][0]["reason"], QUOTE)

    def test_two_requests_from_one_sender_stay_apart(self):
        self.rows[0]["body"] = "## 优先处理\n- **图书馆** · 续借手上的两本书。"
        self.mark(self.focus()["items"][0]["id"], "mute")
        self.today = agenda.shift(DAY, 1)
        self.rows[0]["body"] = "## 优先处理\n- **图书馆** · 周五前交新的借阅资格表。"
        self.assertIn("资格表", self.focus()["items"][0]["detail"])
        self.rows[0]["body"] = "## 优先处理\n- **图书馆** · 续借手上的两本书。"
        self.assertFalse(self.focus()["items"])

    def test_the_next_assignment_is_not_the_last_one(self):
        def ask(text):
            self.rows[0]["body"] = "## 优先处理\n- **课程组** · " + text
            return [v["detail"] for v in self.focus()["items"]]

        ask("请提交第 1 次作业")
        self.mark(self.focus()["items"][0]["id"], "done")
        self.assertEqual(ask("请提交第 1 次作业，附代码"), [])  # The same day's report, corrected.
        self.assertEqual(len(ask("请提交第 2 次作业")), 1)
        self.today = agenda.shift(DAY, 1)
        for text in ("请提交第 2 次作业", "请提交第二次作业", "请在周六前提交第 1 次作业", "请提交第 1 次作业和报告"):
            self.assertEqual(len(ask(text)), 1, text)
        self.assertEqual(ask("请提交第 1 次作业"), [])

    def test_a_source_that_recovers_is_looked_at_again(self):
        self.rows = [{"key": "mail", "label": "邮件", "state": "warning", "body": "今天的邮件没能完整读取。"},
                     {"key": "ai", "label": "AI 日报", "state": "ready", "body": "几条新闻，没有待办。"}]
        self.save()
        self.assertEqual((self.focus()["status"], self.focus()["gaps"]), ("clear", ["mail"]))
        self.rows[0].update(state="ready", body="## 优先处理\n- **教务处** · 今天中午前补交证明。")
        focus = self.focus()
        self.assertEqual((focus["status"], focus["gaps"], focus["partial"]), ("ready", [], True))
        self.assertIn("补交证明", focus["items"][0]["detail"])

    def test_asking_to_see_news_again_brings_it_back(self):
        self.save(new("新书到馆", kind="watch"), new("周末讲座", kind="optional"), new("读书会照片", kind="watch"))
        for title in ("新书到馆", "周末讲座"):
            self.mark(next(v["id"] for v in self.focus()["items"] if v["title"] == title), "later")
        self.today = agenda.shift(DAY, 1)
        self.save()
        self.assertCountEqual([v["title"] for v in self.focus()["carry"]], ["新书到馆", "周末讲座"])

    def test_nothing_to_do_names_the_sources_that_were_not_read(self):
        self.rows += [{"key": "canvas", "label": "课程", "state": "error"},
                      {"key": "week", "label": "周报", "state": "missing"}, {"key": "ai", "label": "每日阅读", "state": "waiting"},
                      {"key": "official", "label": "公众号", "state": "stale", "since": "", "message": "没更新"}]
        self.save()
        focus = self.focus()
        self.assertEqual((focus["status"], focus["gaps"], focus["waiting"]), ("clear", ["canvas", "official"], ["week"]))

    def test_tomorrow_is_kept_even_on_the_last_day(self):
        uid = self.create()
        self.today = agenda.shift(DAY, 7)
        self.assertEqual(self.focus()["carry"][0]["id"], uid)
        self.mark(uid, "later")
        self.today = agenda.shift(DAY, 8)
        self.assertEqual(self.focus()["carry"][0]["id"], uid)
        self.assertEqual(self.read()["open"][0]["id"], uid)
        self.save(new(id=uid))
        self.today = agenda.shift(DAY, 30)
        self.assertFalse(self.focus()["carry"])

    def test_news_does_not_become_unfinished_work_and_handled_days_stay_handled(self):
        self.save(new("新书到馆", kind="watch"), new("周末讲座", kind="optional"),
                  new("社团招新", kind="optional", until=agenda.shift(DAY, 3) + " 18:00"), new("还书"))
        done = next(v for v in self.focus()["items"] if v["title"] == "还书")["id"]
        self.mark(done, "done")
        self.today = agenda.shift(DAY, 1)
        self.assertEqual([v["title"] for v in self.focus()["carry"]], ["社团招新"])
        past = self.focus(DAY)
        self.assertEqual([v["title"] for v in past["handled"]], ["还书"])
        self.assertNotIn("还书", [v["title"] for v in past["items"]])

    def test_badge_counts_what_the_page_counts(self):
        self.save(new("先到期的", until=DAY + " 12:00"), new("还书"), new("讲座", kind="optional"), new("新书", kind="watch"))
        self.assertEqual(briefing.badge(self.root, self), 1)
        self.assertEqual(briefing.badge(self.root, self, own=2), 3)

    def test_a_deadline_still_ahead_keeps_its_place_and_opens_its_day(self):
        until = agenda.shift(DAY, 12)
        uid = self.create(kind="do", until=until + " 08:00")
        self.save(new("湖边新开了步道", kind="watch"))
        self.rows = []
        for offset in (7, 8, 12):
            self.today = agenda.shift(DAY, offset)
            self.assertEqual([v["id"] for v in self.focus()["carry"] if v["until"]], [uid] if offset < 12 else [])
            self.assertIn(uid, [v["id"] for v in self.read()["open"]])
        self.today = agenda.shift(DAY, 13)
        self.assertFalse(self.read()["open"])
        # Yesterday had something to say, and today's reports are not in. Today's deadline still leads.
        self.rows, self.today = [REPORT.copy()], agenda.shift(DAY, 11)
        self.save(new("读书会换了地方", kind="watch"))
        self.rows, self.today = [], until
        early = {**self.edition(), "time": "07:00"}
        focus = briefing.with_highlights(self.root, self, early)["focus"]
        self.assertEqual((focus["status"], [v["id"] for v in focus["carry"]]), ("ready", [uid]))

    def test_a_prompt_from_before_ids_still_works(self):
        row = new()
        del row["id"]
        self.save(row)
        self.assertRegex(self.focus()["items"][0]["id"], "^[a-f0-9]{12}$")

    def test_a_choice_made_before_the_reports_arrive_can_be_taken_back(self):
        uid = self.create(kind="do", until=agenda.shift(DAY, 1) + " 20:00")
        self.save(new("湖边新开了步道", kind="watch"))
        self.today, self.rows = agenda.shift(DAY, 1), []
        for action, group in (("later", "later"), ("done", "handled")):
            self.mark(uid, action)
            focus = briefing.with_highlights(self.root, self, self.edition())["focus"]
            self.assertEqual([v["id"] for v in focus[group]], [uid])
            self.mark(uid, "undo")

    def test_put_off_is_not_done(self):
        uid = self.create()
        self.assertEqual(self.mark(uid, "later")["status"], "later")
        item, = self.focus()["later"]
        self.assertEqual(item["again"], agenda.shift(DAY, 1))

    def test_a_changed_source_is_still_flagged_the_next_day(self):
        uid = self.create()
        self.rows[0]["body"] = "清单不用核对了。" + QUOTE
        self.save()
        self.today = agenda.shift(DAY, 1)
        self.rows = []
        self.assertTrue(next(v for v in self.focus()["carry"] if v["id"] == uid)["recheck"])
        self.rows = [REPORT.copy()]
        self.save(new(id=uid, refs={}))
        self.save()
        self.assertTrue(self.focus()["items"][0]["recheck"])
        self.save(new(id=uid))
        self.assertFalse(self.focus()["items"][0]["recheck"])

    def test_invalid_operation_and_symlink(self):
        uid = self.create()
        for invalid, action in ((uid, "erase"), ("../bad", "mute"), ("0" * 12, "undo")):
            with self.assertRaises(ValueError):
                agenda.mark(self.root, invalid, action, day=DAY, now=dt.datetime.now(LOCAL))
        target = self.root / "target"
        target.write_text("keep")
        path = self.root / ".second-brain/agenda.sqlite3"
        path.unlink()
        try:
            path.symlink_to(target)
        except OSError:
            self.skipTest("needs permission to create links")
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(target.read_text(), "keep")


if __name__ == "__main__":
    unittest.main()
