"""Read-only application queries. Access is a process setting, never a request argument."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import catalog


class Library:
    def __init__(self, directory, *, private=False, vectors=True):
        self.directory = Path(directory).resolve()
        self.private = bool(private)
        self.vectors = bool(vectors)

    def connection(self):
        try:
            return closing(catalog.db_open(self.directory))
        except sqlite3.Error as error:
            raise ValueError("无法载入本地索引，请运行 ./brain build") from error

    def search(
        self, query, *, limit=8, room=None, note_type=None, role=None, status=None, max_distance=1.5
    ):
        window = catalog.publication_window(query, role)
        with self.connection() as db:
            hits, native = catalog.ranked(
                db,
                query,
                private=self.private,
                limit=limit,
                role=role,
                room=room,
                note_type=note_type,
                status=status,
                max_distance=max_distance,
                vectors=self.vectors,
                window=window,
            )
            if not self.vectors or room in {"diary", "events", "navigation"}:
                native = {**native, "available": False, "skipped": True}
            notice = (
                "库里没有找到匹配的记录。"
                if not hits
                else ("找到相关材料，但没有足够匹配的证据直接回答。" if hits[0]["partial"] else "")
            )
            if hits and hits[0]["missing_terms"]:
                notice = "首条相关页未提及「" + "、".join(hits[0]["missing_terms"]) + "」，无法据此确认。"
            if window and not hits:
                day = window["end"] if window["since"] == window["end"] else "所选时段"
                if window["role"] == "diary" and not self.private:
                    notice = "普通书桌不显示私人日记，请从独立入口打开。"
                else:
                    notice = (
                        f"{day} 没有符合条件的{'日报' if window['role'] == 'daily' else '日记'}归档。"
                    )
            return {
                "query": query,
                **({"window": window} if window else {}),
                "results": hits,
                "notice": notice,
                "semantic_backend": native,
                "keyword_hit_count": sum(
                    bool({"fts5", "substring"}.intersection(h["matched_via"])) for h in hits
                ),
                "semantic_hit_count": sum(
                    any(m.endswith("-vector") for m in h["matched_via"]) for h in hits
                ),
                "scope": "相关页仅供核查。事件、成绩或发布状态以原页和所附证据为准。",
            }

    def timeline(self, as_of=None, since=None, project=None, kind=None, limit=80):
        with self.connection() as db:
            data = catalog.timeline(
                db,
                as_of=as_of,
                since=since,
                project=project,
                kind=kind,
                private=self.private,
                limit=limit,
            )
            if not self.private:
                hidden = self._hidden(db)
                for item in data["events"]:
                    if item["evidence"].split("#")[0] in hidden:
                        item["evidence"] = None
                        item["restricted"] = True
            return data

    def review(self, days=7, end=None):
        with self.connection() as db:
            return catalog.review(db, days=days, end=end, private=self.private)

    def pages(self, role=None, limit=None):
        with self.connection() as db:
            return catalog.listing(db, role=role, limit=limit, private=self.private)

    @staticmethod
    def _hidden(db):
        return {row[0] for row in db.execute("SELECT path FROM pages WHERE private=1")}

    @staticmethod
    def _resolve(db, key, private):
        if not key or not isinstance(key, str):
            raise ValueError("需要页面路径或简称")
        key = key.strip().removesuffix(".md").casefold()
        paths = []
        for row in db.execute("SELECT path,title,aliases FROM pages WHERE private<=?", (int(private),)):
            p = row["path"].removesuffix(".md").casefold()
            if key == p or key == p.removeprefix("wiki/"):
                return row["path"]
            if key in (Path(p).name, row["title"].casefold()) or key in [
                a.casefold() for a in json.loads(row["aliases"])
            ]:
                paths.append(row["path"])
        if len(paths) != 1:
            raise ValueError("没有唯一可读的页面，请使用完整 wiki 路径")
        return paths[0]

    def read(self, page, *, for_web=False):
        with self.connection() as db:
            path = self._resolve(db, page, self.private)
            data = catalog.read_page(db, path, private=self.private)
            links = data.pop("links")
            if not self.private:
                private = self._hidden(db)
                data["body"] = catalog.public_body(data["body"], links, private)
                data["sources"] = [s for s in data["sources"] if s.get("vault_path") not in private]
                data["superseded_by"] = [s for s in data["superseded_by"] if s not in private]
            if for_web:
                # Preserve the exact stored text for CLI citations and candidate validation.
                # Show unresolved historic labels as text, not as navigation to a broken page.
                def render(match):
                    dest = links.get(match[0][2:-2])
                    label = match[2] or match[1].split("/")[-1]
                    if not dest:
                        return label
                    return f"[[{dest}|{label}]]"

                data["body"] = catalog.WIKILINK.sub(render, data["body"])
            return data

    def resume(self, project, as_of=None):
        if not project or not re.fullmatch(r"[a-z0-9-]+", project):
            raise ValueError("请输入项目编号")
        history = self.timeline(as_of=as_of, project=project)
        if as_of:
            return history
        with self.connection() as db:
            matches = [
                row["path"]
                for row in db.execute(
                    "SELECT path,info FROM pages WHERE role='project' AND private<=?",
                    (int(self.private),),
                )
                if json.loads(row["info"]).get("project") == project
            ]
        if len(matches) != 1:
            raise ValueError("没有唯一可读的项目")
        p = self.read(matches[0])
        return {
            "project": project,
            "title": p["title"],
            "summary": p["summary"],
            "vault_path": p["vault_path"],
            "next_step": p["next_step"],
            "questions": p["questions"],
            "events": history["events"],
            "related": p["related"],
            "sources": p["sources"],
        }

    def home(self):
        with self.connection() as db:
            items = catalog.listing(db, private=self.private)
            by_role = {}
            for item in items:
                by_role.setdefault(item["role"], []).append(item)
            projects = []
            for card in by_role.get("project", []):
                meta = json.loads(
                    db.execute("SELECT info FROM pages WHERE path=?", (card["vault_path"],)).fetchone()[0]
                )
                projects.append(
                    {
                        **card,
                        "project": meta.get("project"),
                        "next_step": meta.get("next_step"),
                        "questions": meta.get("questions", []),
                    }
                )
            status = catalog.metadata(db)
            return {
                "built": status["built"],
                "private": self.private,
                "vectors": status["native"],
                "projects": projects,
                "latest": by_role.get("daily", [])[:4],
                "decisions": by_role.get("decision", []),
                "reviews": by_role.get("review", []),
                "counts": {role: len(cards) for role, cards in by_role.items()},
            }
