"""Read individual stories from the vault's existing daily layouts, without editing the issues."""

from __future__ import annotations

import datetime as dt
import json
import re

import catalog

HEADING = re.compile(r"^#{2,6} +(.+)")
ORDINAL = re.compile(r"^\d+[.、)．]\s*")
STORY = re.compile(r"\[([^\]\n]+)\]\(https?://aihot\.news/items/([A-Za-z0-9_-]+)[^)]*\)")
FOOTER = re.compile(
    r"^(?:我的思考|个人思考|本次知识库|知识库|来源清单|入库|知识沉淀|参考来源|待核实|开放问题)"
)


def stories(body):
    """Yield one item per original headline with a destination in the local reader.

    The same AI HOT item may be a numbered heading, a list item, or a plain
    link. Older reports use plain numbered headings under a section instead.
    """
    section = -1
    active = None
    seen = set()
    legacy_list = False
    for raw in re.sub(r"<!--[\s\S]*?-->", "", body).splitlines():
        line = raw.strip()
        if not line:
            continue
        heading = HEADING.match(line)
        if heading:
            section += 1
            label = catalog.clean(heading[1])
            if FOOTER.match(label):
                break
            legacy_list = "最重要的" in label
        link = STORY.search(line)
        title = anchor = ""
        if link:
            title = catalog.clean(link[1])
            anchor = "item-" + link[2]
        elif heading and ORDINAL.match(label):
            title = ORDINAL.sub("", label)
            anchor = f"s{section}"
        elif legacy_list and ORDINAL.match(line):
            title = catalog.clean(ORDINAL.sub("", line).split("**  ")[0])
        elif heading:
            if active:
                yield active
            active = None
            continue
        if title:
            if active:
                yield active
            key = catalog.normalize(title)
            active = None
            if key not in seen:
                seen.add(key)
                active = {"title": title, "anchor": anchor, "lines": []}
        if active is not None:
            content = catalog.clean(line)
            if link:
                content = ORDINAL.sub("", content).replace(title, "", 1).strip(" ·：:")
            if content and "〔私人资料〕" not in content and (not title or link):
                active["lines"].append(content)
    if active:
        yield active


def headlines(body, limit=3):
    result = []
    for story in stories(body):
        result.append({"title": story["title"], "anchor": story["anchor"]})
        if len(result) == limit:
            break
    return result


def phrase(value):
    """Literal words, including punctuation in model names. Avoid matching AI inside email."""
    term = catalog.normalize(value)
    left = r"(?<![a-z0-9])" if re.match("[a-z0-9]", term) else ""
    right = r"(?![a-z0-9])" if re.search("[a-z0-9]$", term) else ""
    if re.search(r"\d\.\d+$", term):
        right += r"(?!\.\d)"
    return re.compile(left + re.escape(term) + right)


def snippet(line, start):
    left = max(0, start - 38)
    piece = line[left : left + 112].strip()
    return ("…" if left else "") + piece + ("…" if len(line) > left + 112 else "")


def digest(lib, terms, period=None):
    """Local, opt-in. Count a story once even when more than one phrase matches."""
    if not terms:
        return []
    today = dt.date.today()
    first = period["since"] if period else (today - dt.timedelta(days=6)).isoformat()
    last = period["end"] if period else today.isoformat()
    patterns = [(key, phrase(key)) for key in terms]
    items = []
    with lib.connection() as db:
        hidden = set() if lib.private else lib._hidden(db)
        rows = db.execute(
            """SELECT path,day,body,info FROM pages
                 WHERE role='daily' AND private<=? AND day BETWEEN ? AND ?
                 AND COALESCE(status,'')!='superseded' ORDER BY day DESC,path""",
            (int(lib.private), first, last),
        )
        for row in rows:
            info = json.loads(row["info"])
            if not info["sources"]:
                continue
            body = row["body"]
            if hidden:
                body = catalog.public_body(body, info["links"], hidden)
            for story in stories(body):
                tags, detail = [], ""
                for line in (story["title"], *story["lines"]):
                    text = catalog.normalize(line)
                    for key, pattern in patterns:
                        if key in tags:
                            continue
                        match = pattern.search(text)
                        if match:
                            tags.append(key)
                            if not detail and line != story["title"]:
                                detail = snippet(line, match.start())
                if tags:
                    items.append(
                        {
                            "date": row["day"],
                            "page": row["path"],
                            "title": story["title"],
                            "anchor": story["anchor"],
                            "terms": tags,
                            "excerpt": detail,
                        }
                    )
    return items
