"""Join already written local reports by publication day. Never poll mail or WeChat."""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import bulletins
import catalog
import local_answers as answers
from workspace import Reach

TASKS = {"mail", "canvas", "week"}
SOURCES = {
    "mail": ("邮件", "邮件摘要", "09:00"),
    "groups": ("微信群", "微信晨报", "08:30"),
    "canvas": ("课程", "课程日历", "08:00"),
    "official": ("公众号", "微信晨报", "08:30"),
    "ai": ("每日阅读", "每日阅读", "08:05"),
    "week": ("周报", "周报", "16:00"),
}
SUBJECT = {
    "mail": r"邮箱日报|邮件日报|Outlook (?:摘要|日报)|邮[件箱]摘要|收到.{0,20}封|[昨今]天.{0,35}(?:邮件|来信)|昨日.{0,35}(?:邮件|来信)|封(?:外部)?(?:邮件|来信)",
    "canvas": r"Canvas|课程日历|待完成|作业|待交|完成状态待确认|未来\s*72\s*小时",
    "week": r"本周|一周|周报",
}
FAILED = re.compile(
    r"(?:未能|无法|没能|未成功|没有成功|不能)(?:可靠|正常|完成|成功|完整|直接|重新)*"
    r"(?:生成|连接|读取|访问|检查|查询|获取|打开|核验|核对|核实|加载|拉取)"
    r"|(?:检查|读取|查询|生成|连接|授权|登录)失败|未能完成"
    r"|(?:检查|核对|核查|读取|查询|同步)(?:覆盖|范围|结果)?(?:仍|还|均|都|尚)?"
    r"(?:不完整|不全|未完成|没完成|没有完成)"
)
# A course check may list real deadlines and still have missed whole calendars.
PARTIAL = re.compile(r"覆盖(?:范围)?(?:仍|还)?(?:不完整|不全)")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
# A morning report can arrive on time while one of its own feeds has stopped. The report
# may say so in a marker below its title, for example <!-- 来源 official 断更 2026-12-20 -->.
MARKER = re.compile(r"<!--\s*来源\s+(groups|official)\s+断更\s+(\d{4}-\d{2}-\d{2})\s*-->")
FEED = re.compile(r"公众号|订阅号")
OTHER = re.compile(r"群|邮件|邮箱|课程|作业|Canvas|朋友圈|wx-cli")
STOPPED = re.compile(
    r"没(?:有)?(?:再)?(?:同步|拉取|更新|恢复|补上)|未(?:再)?(?:同步|更新|恢复)|不完整|没有?再?进来|断更|停(?:在|更|了)"
)
RESUMED = re.compile(r"(?:已经?|都)(?:恢复|补上|补齐|同步|更新)|(?<![没未有])恢复(?:正常|同步|更新)")
SINCE = re.compile(r"(?:停在|从|自)\s*(?:20\d\d-)?(\d{1,2})-(\d{1,2})")


def parse_day(text):
    if not DAY.fullmatch(text):
        raise ValueError("日期格式应为 YYYY-MM-DD。")
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise ValueError("请选择有效的日历日期。") from None


def split_wechat(text):
    """Keep all sections. Only explicit public-account headings start an articles section."""
    header, *sections = re.split(r"(?m)(?=^##[ \t]+)", text.lstrip("\ufeff").strip())
    result = {"groups": [], "official": []}
    for section in sections:
        if not section.strip():
            continue
        label = section.splitlines()[0].lstrip("# ").replace("**", "")
        key = "official" if re.match(r"(?:\d+[.、]\s*)?公众号", label) else "groups"
        result[key].append(section.strip())
    if not sections:
        result["groups"].append(header)
        header = ""
    intro = re.sub(r"^#\s*微信晨报\s*[·｜|]?\s*\d{4}-\d{2}-\d{2}", "", header).strip()
    return intro, {key: "\n\n".join(parts).strip() for key, parts in result.items()}


def stopped(intro, day):
    """Feeds a report says have stopped, with the last day of real updates, or "" if not stated."""
    found = {key: parse_day(since).isoformat() for key, since in MARKER.findall(intro)}
    if "official" in found:
        return found
    # One line often covers several feeds. Read it clause by clause and keep the subject, but
    # never carry it into the next sentence.
    current, halted, last = parse_day(day), False, ""
    for sentence in re.split(r"[。！!\n]", intro):
        official = False
        for clause in re.split(r"[，,；;]|[：:](?!\d)", sentence):
            feed, other = FEED.search(clause), OTHER.search(clause)
            if feed and other:
                continue  # "群里转发的公众号文章" is about neither feed.
            if feed or other:
                official = bool(feed)
            if not official:
                continue
            if STOPPED.search(clause):
                halted = True
            elif RESUMED.search(clause):
                halted, last = False, ""
            for month, date in SINCE.findall(clause):
                try:
                    since = dt.date(current.year, int(month), int(date))
                except ValueError:
                    continue
                if since > current:
                    since = since.replace(year=since.year - 1)
                # Different accounts stop on different days. The latest one is when it broke.
                if since < current:
                    last = max(last, since.isoformat())
    if halted:
        found["official"] = last
    return found


def report(key, text, task_id=""):
    """Some notifications wrap the entire answer. Others repeat it as a short push."""
    envelope = re.search(r"<heartbeat>([\s\S]*?)</heartbeat>", text)
    notified = False
    if envelope:
        task = re.search(r"<automation_id>\s*([^<]+?)\s*</automation_id>", envelope[1])
        if task and task_id and task[1] != task_id:
            return ""
        if "<decision>DONT_NOTIFY</decision>" in envelope[1]:
            return ""
        notified = bool(task and "<decision>NOTIFY</decision>" in envelope[1])
        notice = re.search(r"<message>([\s\S]*?)</message>", envelope[1])
        text = answers.clean(text[: envelope.start()] + text[envelope.end() :]) or (
            notice[1] if notice else ""
        )
    text = answers.clean(text)
    if (
        not text
        or text.startswith(("已设置", "已收到", "没关系。"))
        or "<heartbeat>" in text
        or (not notified and not re.search(SUBJECT[key], text[:160], re.IGNORECASE))
    ):
        return ""
    return text


def mail_period(day, body):
    """The mail thread normally covers yesterday. Prefer the date printed in its heading."""
    heading = body.splitlines()[0]
    match = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", heading[:36])
    if match:
        return f"收件日 {int(match[1])} 月 {int(match[2])} 日"
    if re.search("昨天|昨日|前一天", body[:130]):
        prev = parse_day(day) - dt.timedelta(days=1)
        return f"收件日 {prev.month} 月 {prev.day} 日"
    return "收件范围见正文"


def _issue(key, day, body, *, stamp="", intro="", path=""):
    state = "ready"
    if key in TASKS and (FAILED.search(body[:132]) or (key == "canvas" and PARTIAL.search(body))):
        state = "warning"
    result = {"day": day, "body": body, "stamp": stamp, "state": state, "intro": intro}
    if key == "mail":
        result["period"] = mail_period(day, body)
    if key == "ai":
        result.update(path=path, headlines=[r["title"] for r in bulletins.headlines(body)])
    return result


def _scheduled(home, key, task_id):
    identifier, active = answers.profile(home, task_id)
    issues = {}
    for stamp, raw in answers.codex_answers(home, identifier):
        day = stamp[:10]
        body = report(key, raw, task_id)
        if body and day not in issues:
            issues[day] = _issue(key, day, body, stamp=stamp[11:16])
            issues[day].update(via="codex_task", active=active)
    return issues, active


def _wechat(folder, issues, errors):
    if folder.resolve() != folder or not folder.is_dir():
        raise FileNotFoundError
    for path in folder.iterdir():
        if path.suffix != ".md" or not DAY.fullmatch(path.stem):
            continue
        day = path.stem
        try:
            parse_day(day)
            if not answers.readable(path, folder) or path.stat().st_size > 4 * 1024 * 1024:
                raise ValueError
            text = path.read_text(encoding="utf-8-sig")
            title_day = DAY.search(text.partition("\n")[0])
            if not text.strip() or (title_day and title_day[0] != day):
                raise ValueError
            intro, sections = split_wechat(text)
            halted = stopped(intro, day)
            for key, body in sections.items():
                if body:
                    issues[key][day] = _issue(key, day, body, intro=MARKER.sub("", intro).strip())
                    issues[key][day]["via"] = "wechat_daily"
                    if key in halted:
                        issues[key][day].update(state="stale", since=halted[key])
                else:
                    errors[key][day] = "晨报里没有找到这个栏目，请核对原稿。"
        except answers.ERRORS:
            for key in ("groups", "official"):
                errors[key][day] = "这一期微信晨报暂不可读，请核对文件名、日期或正文。"
    # A later report may only say "still not synced". Use the date any report of the same
    # outage gave, and say nothing more precise than the reports did.
    for archive in (issues["groups"], issues["official"]):
        outage = []
        for day in [*sorted(archive), ""]:
            row = archive.get(day)
            if row and row["state"] == "stale":
                outage.append(day)
                continue
            known = min((archive[d]["since"] for d in outage if archive[d]["since"]), default="")
            for d in outage:
                since = known if known < d else ""
                archive[d]["since"] = since
                archive[d]["message"] = f"{since[5:7]}.{since[8:]} 后没更新" if since else "没更新"
            outage = []


class Morning:
    def __init__(self, library, home=None, root=None):
        self.library = library
        if not isinstance(home, Reach):
            home = Reach(root or library.directory.parents[1], home)
        self.home = home
        self.root = home.root
        self.options = home.options

    def _reports(self, issues, errors):
        # Private report files override imported threads for the same day.
        base = self.root / "reports"
        if not base.is_dir():
            return
        if base.resolve() != base:
            raise ValueError("请使用实际目录存放报告。")
        for folder in base.iterdir():
            if not DAY.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():
                continue
            day = folder.name
            for key in SOURCES:
                path = folder / (key + ".md")
                if not path.exists() and not path.is_symlink():
                    continue
                try:
                    parse_day(day)
                    if not answers.readable(path, base) or path.stat().st_size > 4194304:
                        raise ValueError
                    body = path.read_text(encoding="utf-8-sig").strip()
                    if not body:
                        raise ValueError
                    issues[key][day] = _issue(key, day, body)
                    issues[key][day]["via"] = "file"
                    errors[key].pop(day, None)
                except answers.ERRORS:
                    errors[key][day] = "无法读取本期 Markdown，请核对文件、大小和日期。"

    def _archive(self):
        issues = {key: {} for key in SOURCES}
        errors = {key: {} for key in SOURCES}
        for key, task_id in self.options.get("codex_tasks", {}).items():
            try:
                issues[key], active = _scheduled(self.home, key, task_id)
                if not active:
                    errors[key]["status"] = "本机任务当前未启用。"
            except answers.ERRORS:
                errors[key]["status"] = "未能读取 Codex 的任务配置或本机最终答复。"
        try:
            if self.options.get("wechat_daily"):
                _wechat(Path(self.options["wechat_daily"]).expanduser(), issues, errors)
        except answers.ERRORS:
            for key in ("groups", "official"):
                errors[key]["status"] = "请核对微信晨报目录。"
        try:
            for page in self.library.pages(role="daily"):
                if page["date"] and not page.get("private"):
                    issues["ai"][page["date"]] = {"path": page["vault_path"]}
        except answers.ERRORS:
            errors["ai"]["status"] = "日报索引暂不可读。"
        self._reports(issues, errors)
        return issues, errors

    def edition(self, day="", *, now=None):
        now = now or dt.datetime.now(answers.LOCAL)
        today = now.date().isoformat()
        day = day or today
        selected = parse_day(day)
        if selected.year < 2000 or day > today:
            raise ValueError("请选择 2000 年至今天的日期。")
        issues, errors = self._archive()
        rows = []
        for key, (label, source, due) in SOURCES.items():
            previous = max((d for d in issues[key] if d < day), default="")
            row = {
                "key": key,
                "label": label,
                "source": source,
                "due": due,
                "previous": previous,
                "day": day,
            }
            value = issues[key].get(day)
            if value and key == "ai" and value.get("path"):
                try:
                    page = self.library.read(value["path"], for_web=True)
                    value = _issue(key, day, page["body"], path=value["path"])
                    value["via"] = "wiki"
                except answers.ERRORS:
                    errors[key][day] = "这期日报暂时无法打开。"
                    value = None
            if value:
                row.update(value)
            elif day in errors[key] or "status" in errors[key]:
                row.update(state="error", message=errors[key].get(day) or errors[key]["status"])
            elif key == "week" and selected.weekday() != 6:
                row.update(state="weekly", message="周日更新")
            elif today == day and not issues[key]:
                row.update(state="waiting", message="尚未接入报告", due="")
            else:
                row.update(
                    state="missing",
                    message="还没读到今天的结果" if day == today else "当天没有可读记录",
                )
            rows.append(row)
        return {"today": today, "day": day, "time": now.strftime("%H:%M"), "rows": rows}

    def search(self, term, source="", *, clean_up=None):
        """Literal matches only. Keep results out of the ordinary wiki index and browser history."""
        if source and source not in SOURCES:
            raise ValueError("请选择有效的栏目。")
        words = answers.wanted(term)
        issues, errors = self._archive()
        if source in ("", "ai"):
            try:
                with self.library.connection() as db:
                    hidden = self.library._hidden(db)
                    for item in db.execute(
                        "SELECT day,path,body,info FROM pages WHERE role='daily' AND private=0"
                    ):
                        if issues["ai"].get(item["day"], {}).get("path") == item["path"]:
                            issues["ai"][item["day"]]["body"] = catalog.public_body(
                                item["body"], json.loads(item["info"])["links"], hidden
                            )
            except answers.ERRORS:
                errors["ai"]["status"] = "索引暂不可读。"
        matches = []
        for key in [source] if source else SOURCES:
            for day, value in issues[key].items():
                body = value.get("body", "")
                # Clean the whole report first. A cut through a link or a code hides what it was.
                body = clean_up(body) if clean_up else body
                plain = catalog.clean(re.sub(r"<https?://[^<>\s]+>", "", body, flags=re.IGNORECASE))
                folded = plain.lower()
                here = [w for w in words if w in folded]
                if here:
                    first = min(here, key=folded.find)
                    matches.append(
                        {
                            "key": key,
                            "label": SOURCES[key][0],
                            "day": day,
                            "snippet": bulletins.snippet(plain, folded.find(first)),
                            "term": first,
                            "missing": [w for w in words if w not in here],
                        }
                    )
        matches.sort(key=lambda item: item["day"], reverse=True)
        return {
            "matches": answers.best(matches, words),
            "unavailable": [
                SOURCES[key][0]
                for key, error in errors.items()
                if error and (not source or key == source)
            ],
        }
