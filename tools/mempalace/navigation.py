"""Regenerate only explicitly marked directory lists, never the author's commentary."""

from __future__ import annotations

import os
import re
import tempfile
from collections import defaultdict
from datetime import date
from pathlib import Path

import catalog
import yaml

from workspace import ROOT


def rewrite(path, text):
    previous = path.read_text(encoding="utf-8")
    if previous == text:
        return False
    text = re.sub(r"(?m)^updated: .*?$", "updated: " + date.today().isoformat(), text, count=1)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        if path.read_text(encoding="utf-8") != previous:
            raise RuntimeError(f"文件刚被修改，停止覆盖 {path}")
        os.chmod(name, path.stat().st_mode & 0o777)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    return True


def replace(text, tag, body):
    start, end = f"<!-- {tag}:start -->", f"<!-- {tag}:end -->"
    if text.count(start) != 1 or text.count(end) != 1 or text.index(start) >= text.index(end):
        raise ValueError(f"无法定位目录标记 {tag}")
    return text.partition(start)[0] + start + "\n" + body.strip() + "\n" + end + text.partition(end)[2]


def notes(wiki, room):
    for p in sorted((wiki / room).glob("*.md")):
        if p.name == "README.md":
            continue
        raw = p.read_text(encoding="utf-8")
        if not raw.startswith("---\n") or "\n---\n" not in raw[4:]:
            raise ValueError(f"缺少页面元数据 {p}")
        fm = yaml.safe_load(raw[4:].split("\n---\n", 1)[0])
        label = (
            str(fm.get("title") or p.stem)
            .replace("|", "·")
            .replace("]", "」")
            .replace("[", "「")
            .replace("\n", " ")
        )
        yield p.stem, fm, f"- [[{room}/{p.stem}|{label}]]"


def changes(root=ROOT):
    wiki = root / "wiki"
    news, other = defaultdict(list), []
    for slug, fm, link in notes(wiki, "derived"):
        if re.fullmatch(r"daily-brief-\d{4}-\d{2}-\d{2}", slug):
            day = date.fromisoformat(slug[-10:]).isoformat()
            news[day[:7]].append(day)
        elif fm.get("derived_type") == "evidence":
            other.append(link)
    latest = max((d for group in news.values() for d in group), default=None)
    months = []
    for month, days in sorted(news.items(), reverse=True):
        months.append(
            f"### {month} · {len(days)} 期\n\n"
            + "\n".join(f"- [[derived/daily-brief-{d}|{d}]]" for d in sorted(days, reverse=True))
        )
    sources = defaultdict(list)
    for slug, fm, link in notes(wiki, "sources"):
        if slug.startswith("daily-recording-"):
            continue  # Kept intact: the diary tool owns the daily-recordings section.
        if re.fullmatch(r"aihot-daily-\d{4}-\d{2}-\d{2}", slug):
            sources["日报 · " + slug[-10:-3]].append(link)
        else:
            initial = slug[0].lower()
            group = next(
                (
                    key
                    for key in ("A–D", "E–H", "I–L", "M–P", "Q–T", "U–Z")
                    if key[0].lower() <= initial <= key[-1].lower()
                ),
                "其他",
            )
            sources[group].append(link)
    groups = [
        f"#### {key}\n\n" + "\n".join(sources[key])
        for key in sorted(sources)
        if not key.startswith("日报")
    ]
    groups.extend(
        f"#### {key}\n\n" + "\n".join(reversed(sources[key]))
        for key in sorted(sources, reverse=True)
        if key.startswith("日报")
    )
    projects = [
        link + " — " + str(fm.get("next_step") or fm.get("summary") or "打开项目。")
        for _, fm, link in notes(wiki, "concepts")
        if fm.get("entity_type") == "project" and not catalog.is_private_page(fm)
    ]
    decisions = [
        link + " — " + str(fm.get("summary") or "")
        for _, fm, link in notes(wiki, "decisions")
        if not catalog.is_private_page(fm)
    ]
    slots = {
        "index.md": {
            "latest-brief": (
                f"最新日报 [[derived/daily-brief-{latest}|{latest}]] · [[derived/README|全部期次]]"
                if latest
                else "还没有归档。"
            )
        },
        "derived/README.md": {"brief-archive": "\n\n".join(months), "evidence": "\n".join(other)},
        "sources/README.md": {"source-archive": "\n\n".join(groups)},
        "projects/README.md": {"projects": "\n".join(projects)},
        "decisions/README.md": {"decisions": "\n".join(decisions)},
    }
    result = {}
    for rel, sections in slots.items():
        p = wiki / rel
        old = text = p.read_text(encoding="utf-8")
        for label, body in sections.items():
            text = replace(text, label, body)
        if text != old:
            result[p] = text
    return result


def update(root=ROOT, check=False, quiet=False):
    drift = changes(root)
    for path, text in drift.items():
        if not check:
            rewrite(path, text)
        if not quiet:
            print(("待更新 " if check else "已更新 ") + str(path.relative_to(root)))
    return int(check and bool(drift))
