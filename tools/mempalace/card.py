"""One small page for the phone. Rendered inside a T3 Code thread, so it uses that page's theme."""

from __future__ import annotations

import html
import json
import math
import unicodedata

import agenda
import briefing
from desk import safe_child
from morning import SOURCES, parse_day

STYLE = """
ol{margin:0;padding:0;list-style:none;counter-reset:n}
li{display:grid;grid-template-columns:22px 1fr;gap:0 8px;padding:12px 0;border-top:1px solid var(--border);counter-increment:n}
li:first-child{border:0;padding-top:2px}
li:before{content:counter(n);color:var(--muted-foreground);font-variant-numeric:tabular-nums}
b{font-weight:600;line-height:1.45}
p{margin:3px 0 0;color:var(--muted-foreground);font-size:14px;line-height:1.55}
em{font-style:normal;color:var(--warning-foreground,var(--foreground));font-weight:600}
h2{font-size:14px;font-weight:600;color:var(--muted-foreground);margin:18px 0 6px}
dl{margin:0;font-size:14px;line-height:1.55}
dt{font-weight:600;margin-top:8px}
dd{margin:0;color:var(--muted-foreground)}
.lead{margin:0 0 10px;font-size:14px}
"""


def deadline(until, today):
    if not until:
        return ""
    day, time = until.split(" ")
    evening = int(time[:2]) >= 18
    if day == today:
        return ("今晚 " if evening else "今天 ") + time
    if day == agenda.shift(today, 1):
        return ("明晚 " if evening else "明天 ") + time
    return f"{int(day[5:7])} 月 {int(day[8:])} 日 {time}"


def lines(value, per):
    """Rows a phone needs, counting two Latin letters as one Chinese character."""
    width = sum(1 if unicodedata.east_asian_width(c) in "WFA" else 0.56 for c in value)
    return math.ceil(width / per) if value else 0


def render(focus, rows, projects, today, now):
    text = html.escape
    items = [v for v in focus["items"] + focus["carry"] if not v["until"] or v["until"] >= now]
    # Counted and ordered as on the front page: what must be done, what may be, what to know.
    rank = {"optional": 1, "watch": 2}
    items.sort(key=lambda v: rank.get(v["kind"], 0))
    todo = [v for v in items if v["kind"] in ("do", "check")]
    kinds = [v["kind"] for v in items]
    date = parse_day(today)
    title = f"{date.month} 月 {date.day} 日 星期{'一二三四五六日'[date.weekday()]}"
    unread = "，".join(
        "、".join(SOURCES[key][0] for key in keys) + state
        for keys, state in ((focus.get("gaps"), "没读全"), (focus.get("waiting"), "还没到")) if keys
    )
    lead = {
        "pending": "今天的还没整理好，先把已经到的列在这里。" if items else "今天的还没整理好。",
        "recap": "今天的还没到，先看昨天的。",
        "clear": "读到的里面没有要处理的事。" if unread else "今天没有要处理的事。",
        "later": "今天没有别的要处理，推迟的到时候再提醒。",
        "done": "整理出来的都处理完了。" if unread else "今天的都处理完了。",
    }.get(focus["status"], "")
    if focus["status"] in ("clear", "done", "later"):
        if unread:
            lead += unread + "。"
        if focus.get("written") and focus.get("partial"):
            lead = lead.replace("今天没有", "上次整理时没有") + "之后又有新内容，还没整理。"

    # T3 Code wants the height up front. On a phone the frame is about 360 pixels wide.
    height = 20 + (22 * lines(lead, 23) + 10 if lead else 0)

    def entry(item):
        nonlocal height
        tags = [f"<em>{text(deadline(item['until'], today))} 截止</em>"] if item["until"] else []
        if item["kind"] in ("watch", "optional"):
            tags.append("留意" if item["kind"] == "watch" else "可选")
        if item["days"] > 1:
            tags.append(f"连续 {item['days']} 天")
        if item.get("recheck"):
            tags.append("来源后来有更新，以原文为准")
        notes = "".join(f"<p>{v}</p>" for v in (text(item["detail"]), " · ".join(tags)) if v)
        height += 25 + 24 * lines(item["title"], 19) + (25 if tags else 0)
        height += 22 * lines(item["detail"], 21) + (3 if item["detail"] else 0)
        return f"<li><div><b>{text(item['title'])}</b>{notes}</div></li>"

    body = f'<p class="lead">{text(lead)}</p>' if lead else ""
    body += "<ol>" + "".join(map(entry, items)) + "</ol>" if items else ""
    fresh = [p for p in projects if p["refs"] and p["day"] >= agenda.shift(today, -1)]
    if fresh:
        body += "<h2>项目</h2><dl>" + "".join(
            f"<dt>{text(p['title'])}</dt><dd>{text(p['progress'].rstrip('。'))}。下一步：{text(p['next'])}</dd>"
            for p in fresh
        ) + "</dl>"
        height += 45 + sum(32 + 22 * lines(p["progress"] + "。下一步：" + p["next"], 23) for p in fresh)
    gaps = [f"{SOURCES[r['key']][0]} {r['message']}" for r in rows if r["state"] == "stale"]
    gaps += [SOURCES[r["key"]][0] + "没读全" for r in rows if r["state"] in ("warning", "error")]
    if gaps:
        body += f"<h2>来源</h2><dl><dd>{text('，'.join(gaps))}</dd></dl>"
        height += 45 + 22 * lines("，".join(gaps), 23)

    count = "，".join(
        f"{n} 件{name}" for n, name in (
            (len(todo), "要处理"), (kinds.count("optional"), "可选"), (kinds.count("watch"), "留意")
        ) if n
    )
    opening = {
        "recap": "今天的还没到，先看昨天的：",
        "pending": "今天的还没整理好，已经到的里有 ",
    }.get(focus["status"], "今天 ")
    reply = f"{opening}{count}。" if count else lead
    dated = sorted((v for v in todo if v["until"]), key=lambda v: v["until"])
    if dated:
        first = dated[0]
        reply += f"最近的截止是{deadline(first['until'], today)}：{first['title']}。"
        if first.get("recheck"):
            reply += "这条的来源后来有更新，时间以原文为准。"
    page = (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        f"<title>{text(title)}</title><style>{STYLE}</style><body>{body}</body></html>"
    )
    return {
        "title": title, "height": min(max(height, 80), 2000), "reply": reply,
        "items": [f"{n}. {v['title']}" for n, v in enumerate(items, 1)],
    }, page


def write(root, feed, projects):
    issue = briefing.with_highlights(root, feed, feed.edition())
    result, page = render(
        issue["focus"], issue["rows"], projects, issue["today"], issue["today"] + " " + issue["time"]
    )
    folder = safe_child(root, ".second-brain")
    folder.mkdir(mode=0o700, exist_ok=True)
    path = safe_child(folder, "card.html")
    path.write_text(page, encoding="utf-8")
    path.chmod(0o600)
    return json.dumps({"path": str(path), **result}, ensure_ascii=False, indent=2)
