"""Small local workspace and a completely synthetic, date-relative walkthrough."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import yaml
import navigation

ZONE = timezone(timedelta(hours=8))


def block(name):
    return f"<!-- {name}:start -->\n\n<!-- {name}:end -->"


def write(root, path, text):
    dest = root / path
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with dest.open("x", encoding="utf-8") as file:
        file.write(text.strip() + "\n")


def create(root, demo=False):
    date = datetime.now(ZONE).date()
    day = date.isoformat()
    yesterday = (date - timedelta(days=1)).isoformat()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for sub in (
        "wiki/diary",
        "wiki/topics",
        "wiki/concepts",
        "raw",
        "inbox/markdown",
        "inbox/web",
        "reports",
        "answers/codex",
        "answers/claude",
    ):
        (root / sub).mkdir(mode=0o700, parents=True, exist_ok=True)

    def note(path, title, body, **props):
        data = {"title": title, "updated": day, "status": "active", **props}
        front = yaml.safe_dump(data, allow_unicode=True, sort_keys=False).strip()
        write(root, "wiki/" + path + ".md", f"---\n{front}\n---\n\n# {title}\n\n{body}")

    note("log", "更新记录", f"## {day} 初始化\n\n资料库已创建。")
    note(
        "derived/second-brain-wake-up",
        "从这里开始",
        "点右上角「记一条」写下一个问题，笔记保存在 inbox/markdown。\n\n"
        "在 wiki/topics 新建 Markdown 可以加入知识库。阅读项目时可收藏原文或加入待办。",
        sources=["wiki/log.md"],
    )
    note(
        "derived/second-brain-maintenance-dashboard",
        "整理资料",
        "在终端运行 ./brain check 检查索引。原始材料存放在 raw，整理后用来源页记录出处。",
        sources=["wiki/log.md"],
    )
    for folder, title, labels in [
        ("derived", "日报和回顾", ["brief-archive", "evidence"]),
        ("projects", "项目", ["projects"]),
        ("sources", "来源", ["source-archive"]),
        ("decisions", "决策", ["decisions"]),
    ]:
        note(folder + "/README", title, "\n\n".join(block(name) for name in labels))
    index = "## 阅读起点\n\n- [[derived/second-brain-wake-up|从这里开始]]\n\n"
    if demo:
        index += "## 在城里观察自然\n\n- [[topics/sound-map|如何画一张声音地图]]\n- [[decisions/short-route|为什么只保留三站]]\n\n"
        title = "河岸声音地图"
        write(
            root,
            "raw/walk.md",
            "试走记录（虚构）\n\n五站走完需要 80 分钟，三站约 45 分钟。图书馆门前有一片适合听鸟的树荫。",
        )
        evidence = "wiki/sources/walk.md"
        note(
            "sources/walk",
            "河岸步道试走记录",
            "从图书馆走到芦苇湾。三站试走用了 45 分钟，五站需要 80 分钟。",
            raw_path="raw/walk.md",
            sources=["raw/walk.md"],
            source_type="field",
        )
        note(
            "topics/sound-map",
            "如何画一张声音地图",
            "先闭眼听一分钟，再在纸上标出方向、距离和节奏。\n\n## 三种声音\n\n"
            "- 近处的脚步和翻书声\n- 风吹过芦苇的摩擦声\n- 远处桥上的车铃声\n\n对照[[sources/walk|试走记录]]，下一次可以在相同地点比较清晨和黄昏。",
            sources=[evidence],
            summary="从身边的声音开始记录一条步道。",
        )
        note(
            "concepts/field-notes",
            title,
            "从图书馆到芦苇湾，画一张可以听见的地图。\n\n"
            "## 路线\n\n图书馆、石桥、芦苇湾。先阅读[[topics/sound-map|声音记录方法]]，再核对[[decisions/short-route|路线选择]]。",
            entity_type="project",
            project="field-notes",
            summary="给初次观鸟的读者设计一次 45 分钟的声音散步。",
            questions=["石桥的车声会盖过鸟声吗？"],
            next_step="确认集合地点，再印 12 份空白地图。",
            sources=[evidence],
            milestones=[
                {
                    "day": yesterday,
                    "known": day,
                    "kind": "观察",
                    "evidence": evidence,
                    "summary": "试走三站用时 45 分钟。",
                }
            ],
        )
        note(
            "decisions/short-route",
            "为什么只保留三站",
            "五站试走超过了活动时长。保留三站，让每一站都有安静听一分钟的时间。",
            project="field-notes",
            summary="第一次活动用三站路线。",
            sources=[evidence],
            milestones=[
                {
                    "day": day,
                    "known": day,
                    "kind": "决定",
                    "evidence": evidence,
                    "summary": "将步道从五站减为三站。",
                }
            ],
        )
        for when, topic, paragraph in [
            (
                yesterday,
                "图书馆试走开放",
                "阅读推广小组走过河岸步道，建议观察桥下与桥上的声音差异。",
            ),
            (
                day,
                "声音地图工作坊开放报名",
                "图书馆准备了录音工具，读者可以对照同一条步道在清晨与黄昏的鸟鸣。",
            ),
        ]:
            note(
                "derived/daily-brief-" + when,
                "自然手记 · " + when,
                f"## 1. {topic}\n\n{paragraph}\n\n## 2. 一分钟练习\n\n在纸上画出你能听到的最远的声音。",
                date=when,
                sources=[evidence],
            )
        for key, text in {
            "mail": "## 图书馆来信\n\n### 优先处理\n\n- **确认活动室** 明天中午前回信确认使用南门小厅，保留十二个座位。",
            "groups": "## 要我处理的事\n\n- **确认集合点** 领队建议改到图书馆南门，雨天也能等候。\n\n## 重点群 · 城南自然社\n\n志愿者可以带一台备用录音机。",
            "canvas": "声音设计工作坊下周开放，未来三天暂无需要提交的作业。",
            "official": "## 本周推荐\n\n- **怎样听出远近** 画三个同心圆，记录身边、街角和远处的声音。",
            "week": "本周完成河岸试走。三站路线比五站节省约三十五分钟，下一步确认集合点。",
        }.items():
            write(root, f"reports/{day}/{key}.md", text)
        write(
            root,
            f"reports/{yesterday}/mail.md",
            "## 图书馆来信\n\n第一轮试走已结束，等待活动室安排。",
        )
        write(
            root,
            "answers/claude/路线怎么缩短.md",
            "保留图书馆、石桥和芦苇湾三站，每站留一分钟听环境声。",
        )
        write(
            root,
            "answers/codex/怎样做纸质地图.md",
            "先画出三个观察点，再给每一站留一块空白，让读者标注声音。",
        )
    note("index", "第二大脑", index + "## 日报\n\n" + block("latest-brief"))
    navigation.update(root, quiet=True)


def demo_focus(root, library):
    from briefing import edition_id, location, save
    from morning import Morning
    import notes
    import workspace

    if not workspace.DEMO:
        return
    day = root.name
    if location(root, day).exists():
        return
    issue = Morning(library, root=root).edition(day)
    now = datetime.now(ZONE)
    tomorrow = (now.date() + timedelta(days=1)).isoformat()
    save(
        root,
        issue,
        {
            "day": day,
            "edition": edition_id(issue),
            "items": [
                {
                    "id": "new",
                    "kind": "do",
                    "title": "给图书馆回信，确认南门小厅",
                    "detail": "要十二个座位，顺便确认雨天能不能在南门等",
                    "refs": {"mail": "保留十二个座位", "groups": "建议改到图书馆南门"},
                    "until": tomorrow + " 12:00",
                },
                {
                    "id": "new",
                    "kind": "check",
                    "title": "备用录音机还没定由谁带",
                    "detail": "自然社有人愿意带一台，出发前定下交接人",
                    "refs": {"groups": "备用录音机"},
                },
                {
                    "id": "new",
                    "kind": "optional",
                    "title": "给散步地图加一页听觉练习",
                    "detail": "画三个同心圆，分别记身边、街角和远处的声音",
                    "refs": {"official": "画三个同心圆", "ai": "一分钟练习"},
                },
                {
                    "id": "new",
                    "kind": "watch",
                    "title": "未来三天没有要交的作业",
                    "detail": "",
                    "refs": {"canvas": "暂无需要提交的作业"},
                },
            ],
        },
    )
    # What the AIs keep between conversations, including one line that has since changed.
    access = workspace.Reach(root)

    def keep(text, quote, source, **extra):
        notes.save(root, library, access, {
            "day": day, "until": now.isoformat(timespec="seconds"), "drop": [],
            "add": [{"subject": "河岸声音地图", "text": text, "refs": {source: quote}, **extra}],
        }, now)

    import local_answers

    saved = {t["title"]: t["id"] for t in local_answers.conversations(access)["threads"]}
    keep("第一次活动只走图书馆、石桥、芦苇湾三站", "保留图书馆、石桥和芦苇湾三站", saved["路线怎么缩短"])
    keep("地图每一站留一块空白，给读者标注声音", "给每一站留一块空白", saved["怎样做纸质地图"])
    keep("集合点还没定", "确认集合点", "groups")
    old = next(r["id"] for r in notes.current(root) if r["text"] == "集合点还没定")
    keep("集合点改到图书馆南门，雨天也能等", "领队建议改到图书馆南门，雨天也能等候", "groups", replaces=old,
         remind={"on": tomorrow, "title": "印好 12 份空白地图再出发"})
