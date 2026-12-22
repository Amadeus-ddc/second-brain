"""Read-only vault audit. Errors are structural, warnings require looking at the source."""

from __future__ import annotations

import json
import re
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path

import catalog
import navigation


def audit(root: Path, output: Path, *, private=False):
    root = root.resolve()
    summary = json.loads((output / "status-summary.json").read_text(encoding="utf-8"))
    records = [
        json.loads(line) for line in (output / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    by_path = {r["vault_path"]: r for r in records}
    problems, warnings, due = [], [], []
    raw_refs, projects = set(), set()
    raw = {
        p.relative_to(root).as_posix()
        for p in (root / "raw").rglob("*")
        if p.is_file()
        and p.name != "README.md"
        and not any(s.startswith(".") for s in p.relative_to(root).parts)
    }

    def display(record):
        return record["vault_path"] if private or not record["private"] else "〔私人资料〕"

    def label(path):
        return (
            display(by_path[path])
            if path in by_path
            else ("〔私人资料〕" if not private and catalog.is_private_path(path) else path)
        )

    missing_dates, missing_sources, unresolved = Counter(), [], {}
    link_types = Counter()
    for r in records:
        title = display(r)
        if not (root / r["vault_path"]).is_file() or not (output / r["export_path"]).is_file():
            problems.append(f"原页或导出缺失 {title}")
        if r["room"] not in catalog.HIDDEN:
            if not r["updated"]:
                missing_dates[r["room"]] += 1
            if not r["status"]:
                problems.append(f"缺少 status {title}")
            if not r["sources"]:
                missing_sources.append(title)
                if not re.fullmatch(r"daily-brief-\d{4}-\d{2}-\d{2}", r["note_name"]):
                    problems.append(f"缺少 sources {title}")
        if r["review_after"]:
            try:
                if date.fromisoformat(r["review_after"]) <= date.today():
                    due.append(r)
            except ValueError:
                problems.append(f"复核日期非法 {title}")
        if r["unresolved_wikilinks"]:
            unresolved[title] = unresolved.get(title, 0) + len(r["unresolved_wikilinks"])
            for raw_link in r["unresolved_wikilinks"]:
                target = raw_link.partition("|")[0].removesuffix(".md").removeprefix("wiki/")
                attached = r["details"].get("attachments", {}).get(raw_link)
                if attached and (root / attached).is_file():
                    link_types["文件存在，未编成正式页"] += 1
                elif target.startswith("sources/"):
                    link_types["来源页未定位"] += 1
                elif "/" in target:
                    link_types["其他路径待核对"] += 1
                else:
                    link_types["概念或名称待核对"] += 1
        references = set(r["sources"] + r["superseded_by"] + r["supersedes"])
        references.update(s for s in r["based_on"] if "/" in s or s.endswith(".md"))
        if r["raw_path"]:
            references.add(r["raw_path"])
        for ref in references:
            if ref.startswith(("https://", "http://")):
                continue
            path = ref.partition("#")[0]
            target = (root / path).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                problems.append(f"引用无法定位 {title} → {label(path)}")
            if (
                r["room"] == "sources"
                and path.startswith("raw/")
                and (ref == r["raw_path"] or ref in r["sources"])
            ):
                raw_refs.add(path)
        if r["entity_type"] == "project":
            info = r["details"]
            key = info.get("project", "")
            if (
                not re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", key)
                or key in projects
                or key == "diary"
                or not info.get("summary")
                or not info.get("next_step")
            ):
                problems.append(f"请核对项目编号、摘要和下一步 {title}")
            projects.add(key)
    for r in records:
        if r["room"] == "decisions" and (
            r["details"].get("project") not in projects or not r["details"].get("milestones")
        ):
            problems.append(f"决策缺少有效项目或事件 {display(r)}")
    if raw - raw_refs:
        problems.extend("原件缺少来源页 " + label(p) for p in sorted(raw - raw_refs))
    if missing_sources:
        warnings.append({"缺来源的内容页": missing_sources})
    if unresolved:
        warnings.append({"未解析的双链次数": unresolved, "按目标分类": dict(link_types)})
    if missing_dates:
        warnings.append({"缺 updated 的历史页面": dict(missing_dates)})
    if due:
        warnings.append(
            {
                "复核日期已到": dict(Counter(r["room"] for r in due)),
                "优先阅读": [
                    display(r) for r in due if r["room"] != "sources" and (private or not r["private"])
                ],
            }
        )
    if summary["illegal_status_paths"]:
        problems.append("存在非法的生命周期状态")
    for path in navigation.changes(root):
        problems.append("导航区块有变化，请运行 ./brain sync  " + str(path.relative_to(root)))
    with closing(catalog.db_open(output)) as db:
        meta = catalog.metadata(db)
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            problems.append("SQLite 完整性检查失败")
        paths = {row[0] for row in db.execute("SELECT path FROM pages")}
        fts = db.execute("SELECT COUNT(*) FROM lookup").fetchone()[0]
        if not (
            len(records) == len(paths) == meta["record_count"] == summary["total_records"] == fts
            and paths == set(by_path)
        ):
            problems.append("正文、清单、全文索引记录不一致")
        edges = db.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
        with (output / "kg-edges.jsonl").open(encoding="utf-8") as f:
            if edges != sum(1 for s in f if s.strip()) or edges != summary["total_edges"]:
                problems.append("关系统计不一致")
        if db.execute(
            "SELECT COUNT(*) FROM vectors v LEFT JOIN pages p ON p.path=v.path WHERE p.path IS NULL OR p.private=1"
        ).fetchone()[0]:
            problems.append("向量索引含不可见或未知页面")
        vectors = db.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]
        if vectors != meta["native"]["vectors"]:
            problems.append("本机向量记录数不一致")
        passages = 0
        if "passages" in meta["native"]:
            passages, invalid = db.execute(
                "SELECT count(*),sum(p.path IS NULL OR p.private=1 OR "
                "p.role NOT IN ('knowledge','review','project','decision') OR v.path IS NULL) "
                "FROM passages s LEFT JOIN pages p ON p.path=s.path LEFT JOIN vectors v ON v.path=s.path"
            ).fetchone()
            if invalid or passages != meta["native"]["passages"]:
                problems.append("分段向量中存在不可见、未登记或缺失的记录")
        if not meta["native"]["available"]:
            warnings.append("当前使用全文检索，本机语义排序不可用。")
        history, local = db.execute("SELECT COUNT(*), SUM(private=0) FROM history").fetchone()
        roles = dict(db.execute("SELECT role, count(*) FROM pages GROUP BY role"))
        if history != meta["history_count"]:
            problems.append("时间线记录不一致")
    return {
        "ok": not problems,
        "built": meta["built"],
        "records": len(records),
        "edges": edges,
        "roles": roles,
        "raw_mapped": len(raw_refs & raw),
        "raw_total": len(raw),
        "events": history,
        "public_events": local or 0,
        "vectors": vectors,
        "passages": passages,
        "unresolved_links": sum(unresolved.values()),
        "due": len(due),
        "warnings": warnings,
        "errors": problems,
    }


def verify(root, output, *, private=False):
    report = audit(root, output, private=private)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(not report["ok"])
