from __future__ import annotations

import argparse
import json
import os
from workspace import ROOT
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

_REAL_STDOUT = sys.stdout
_REAL_STDOUT_FD = None
try:
    _REAL_STDOUT_FD = os.dup(1)
    os.dup2(2, 1)
except (OSError, AttributeError):
    pass
sys.stdout = sys.stderr

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog
from reader import Library

try:
    from mempalace.palace import get_closets_collection, get_collection
    from mempalace.searcher import search_memories

    _MEMPALACE_IMPORT_ERROR: Exception | None = None
except Exception as error:  # pragma: no cover - graceful degradation path
    get_closets_collection = None
    get_collection = None
    search_memories = None
    _MEMPALACE_IMPORT_ERROR = error

FRONTMATTER_PATTERN = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)
HEADING_PATTERN = re.compile(r"^(#{2,6})\s+(.*)$")
# Published revisions only, newest first. A strict client drops a server that answers with a
# version it has never heard of.
SUPPORTED_PROTOCOL_VERSIONS = [
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
]
MAX_TOOL_LIMIT = 100


class AdapterError(RuntimeError):
    pass


class SecondBrainAdapter:
    def __init__(
        self,
        *,
        vault_root: Path,
        output_dir: Path,
        palace_dir: Path,
        wing: str,
        private: bool = False,
        vectors: bool = True,
    ) -> None:
        self.vault_root = vault_root
        self.output_dir = output_dir
        self.palace_dir = palace_dir
        self.wing = wing
        self.private = private
        self.library = Library(output_dir, private=private, vectors=vectors)
        self._generation = None
        self._private_paths: set[str] = set()
        self.manifest_path = self.output_dir / "manifest.jsonl"
        self.edges_path = self.output_dir / "kg-edges.jsonl"
        self.summary_path = self.output_dir / "status-summary.json"
        self._manifest: list[dict[str, Any]] | None = None
        self._manifest_by_vault: dict[str, dict[str, Any]] | None = None
        self._lookup: dict[str, dict[str, Any]] | None = None
        self._sections_cache: dict[str, dict[str, str]] = {}
        self._body_cache: dict[str, str] = {}
        self._edge_cache: list[dict[str, Any]] | None = None
        self._status_summary: dict[str, Any] | None = None
        self._records_by_export_name: dict[str, list[dict[str, Any]]] | None = None
        self._records_by_export_abs_path: dict[str, dict[str, Any]] | None = None

    @staticmethod
    def default_vault_root() -> Path:
        return ROOT

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> "SecondBrainAdapter":
        vault_root = Path(args.vault_root).resolve()
        output_dir = Path(args.output_dir).resolve()
        palace_dir = Path(args.palace_dir).resolve()
        return cls(
            vault_root=vault_root,
            output_dir=output_dir,
            palace_dir=palace_dir,
            wing=args.wing,
            private=args.private,
            vectors=not args.lexical,
        )

    def search(
        self,
        *,
        query: str,
        limit: int = 5,
        room: str | None = None,
        note_type: str | None = None,
        status: str | None = None,
        max_distance: float = 1.5,
        role: str | None = None,
    ) -> dict[str, Any]:
        if not query.strip() or len(query) > 500:
            raise AdapterError("请输入 1 到 500 字")
        limit = max(1, min(limit, MAX_TOOL_LIMIT))
        result = self.library.search(
            query,
            limit=limit,
            room=room,
            note_type=note_type,
            status=status,
            role=role,
            max_distance=max_distance,
        )
        result["filters"] = {
            "room": room,
            "type": note_type,
            "status": status,
            "role": role,
            "max_distance": max_distance,
            "wing": self.wing,
        }
        result["dropped_non_page_semantic_hits"] = 0
        # A separately installed MemPalace remains optional. Only merge visible, mapped records.
        if (
            not result["semantic_backend"].get("available")
            and not result["semantic_backend"].get("skipped")
            and self.library.vectors
            and _MEMPALACE_IMPORT_ERROR is None
        ):
            semantic = self._semantic_hits(
                query=query,
                room=room,
                note_type=note_type,
                status=status,
                limit=max(2 * limit, 10),
                max_distance=max_distance,
            )
            result["semantic_backend"] = semantic["backend"]
            result["dropped_non_page_semantic_hits"] = semantic["dropped_non_page_hits"]
            merged = {}
            for hit in result["results"]:
                self._merge_search_hit(merged, {**hit, "_key": hit["vault_path"]})
            for hit in semantic["hits"]:
                if hit["vault_path"] not in self.manifest_by_vault():
                    continue
                if role and self.library.read(hit["vault_path"])["role"] != role:
                    continue
                self._merge_search_hit(merged, hit)
            result["results"] = sorted(merged.values(), key=lambda h: -h["rank_score"])[:limit]
            for hit in result["results"]:
                hit.pop("_key", None)
                hit["matched_via"] = sorted(hit["matched_via"])
            result["semantic_hit_count"] = sum("semantic" in h["matched_via"] for h in result["results"])
        return result

    def reload_if_changed(self):
        stamp = self.summary_path.stat()
        generation = (stamp.st_ino, stamp.st_mtime_ns)
        if self._generation != generation:
            self.__init__(
                vault_root=self.vault_root,
                output_dir=self.output_dir,
                palace_dir=self.palace_dir,
                wing=self.wing,
                private=self.private,
                vectors=self.library.vectors,
            )
            self._generation = generation

    def public_headings(self, summary):
        return [
            h
            for h in summary.get("recent_log_headings", [])
            if self.private or not re.search(r"diary|recording|录音|日记|私人", h, re.I)
        ]

    def visible_ref(self, path):
        if self.private:
            return True
        self.manifest()
        target = path.partition("#")[0]
        return target not in self._private_paths and not catalog.is_private_path(target)

    def wake_up(self) -> dict[str, Any]:
        summary = self.status_summary()
        wake_up_path = summary.get("wake_up_path") or "wiki/derived/second-brain-wake-up.md"
        record = self.require_record(wake_up_path)
        sections = self.note_sections(record["vault_path"])
        body = self.note_body(record["vault_path"])

        return {
            "path": record["vault_path"],
            "title": record["title"],
            "type": record.get("type"),
            "status": record.get("status"),
            "review_after": record.get("review_after"),
            "based_on": [p for p in record.get("based_on", []) if self.visible_ref(p)],
            "sources": [p for p in record.get("sources", []) if self.visible_ref(p)],
            "recent_log_headings": self.public_headings(summary),
            "current_system_state": extract_list_items(sections.get("当前系统状态", "")),
            "recent_changes": extract_list_items(sections.get("最近变化", "")),
            "recommended_paths": {
                "understand_the_system": extract_list_items(
                    sections.get(
                        "当前重点入口 / 推荐起手阅读路径::如果你要快速理解这个 second-brain 是怎么工作的",
                        "",
                    )
                ),
                "mature_knowledge_line": extract_list_items(
                    sections.get(
                        "当前重点入口 / 推荐起手阅读路径::如果你要进入当前最成熟的一条知识主线",
                        "",
                    )
                ),
                "climb_from_sources": extract_list_items(
                    sections.get("当前重点入口 / 推荐起手阅读路径::如果你要从 source 层向上爬", "")
                ),
            },
            "follow_up_candidates": {
                "candidate_topics_or_concepts": extract_list_items(
                    sections.get("待跟进页面::需要继续吸收更多 source 的候选主题 / 概念", "")
                ),
                "content_to_expand": extract_list_items(
                    sections.get("待跟进页面::需要继续长的内容层", "")
                ),
            },
            "next_steps": extract_list_items(sections.get("当前开放问题 / 下一步建议", "")),
            "boundaries": extract_list_items(sections.get("已知边界", "")),
            "text": body.strip(),
            "projects": self.library.home()["projects"],
            "recent_events": self.library.timeline(limit=5)["events"],
        }

    def status(self) -> dict[str, Any]:
        summary = self.status_summary()
        dashboard_path = (
            summary.get("maintenance_dashboard_path")
            or "wiki/derived/second-brain-maintenance-dashboard.md"
        )
        record = self.require_record(dashboard_path)
        sections = self.note_sections(record["vault_path"])

        return {
            "generated_at": summary.get("generated_at"),
            "wing": self.wing,
            "export_status": {
                "total_records": summary.get("total_records", 0),
                "total_edges": summary.get("total_edges", 0),
                "by_room": summary.get("by_room", {}),
                "by_type": summary.get("by_type", {}),
                "by_status": summary.get("by_status", {}),
            },
            "palace_index": self.palace_index_status(),
            "local_index": summary.get("catalog", {}),
            "wake_up_path": summary.get("wake_up_path"),
            "maintenance_dashboard_path": dashboard_path,
            "recent_log_headings": self.public_headings(summary),
            "review_after_due": [
                p for p in summary.get("review_after_due", []) if p in self.manifest_by_vault()
            ],
            "illegal_status_paths": [
                p for p in summary.get("illegal_status_paths", []) if self.visible_ref(p)
            ],
            "unresolved_wikilinks": [
                e
                for e in summary.get("unresolved_wikilinks", [])
                if e["vault_path"] in self.manifest_by_vault()
            ],
            "review_queue": extract_list_items(
                sections.get("Draft / Stale / Review Queue::Review Queue", "")
            ),
            "draft_checks": extract_list_items(
                sections.get("Draft / Stale / Review Queue::Draft 页面", "")
            ),
            "stale_checks": extract_list_items(
                sections.get("Draft / Stale / Review Queue::Stale 页面", "")
            ),
            "lifecycle_checks": extract_list_items(sections.get("生命周期异常", "")),
            "missing_concepts_candidates": extract_list_items(sections.get("缺失的 Concepts", "")),
            "recommended_repairs": extract_list_items(sections.get("建议修复项", "")),
        }

    def kg_query(
        self,
        *,
        entity: str,
        direction: str = "both",
        relation: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        entity = entity.strip()
        if not entity:
            raise AdapterError("entity 不能为空")
        if direction not in {"outgoing", "incoming", "both"}:
            raise AdapterError("direction 必须是 outgoing、incoming 或 both")
        limit = max(1, min(limit, MAX_TOOL_LIMIT))
        relation = relation.strip() if relation else None

        resolved = self.resolve_record(entity)
        entity_key = resolved["vault_path"] if resolved else self.canonical_entity_key(entity)
        outgoing: list[dict[str, Any]] = []
        incoming: list[dict[str, Any]] = []

        for edge in self.edges():
            if relation is not None and edge["relation"] != relation:
                continue
            if direction in {"outgoing", "both"} and edge["source_canonical"] == entity_key:
                outgoing.append(self.edge_view(edge, "outgoing"))
            if direction in {"incoming", "both"} and edge["target_canonical"] == entity_key:
                incoming.append(self.edge_view(edge, "incoming"))

        outgoing = outgoing[:limit]
        incoming = incoming[:limit]
        result_count = len(outgoing) + len(incoming)

        return {
            "query": entity,
            "resolved_entity": self.brief_record(resolved) if resolved else None,
            "direction": direction,
            "relation_filter": relation,
            "count": result_count,
            "outgoing": outgoing,
            "incoming": incoming,
            "outgoing_by_relation": dict(Counter(item["relation"] for item in outgoing)),
            "incoming_by_relation": dict(Counter(item["relation"] for item in incoming)),
            "suggestions": [] if resolved or result_count > 0 else self.record_suggestions(entity),
        }

    def palace_index_status(self) -> dict[str, Any]:
        if _MEMPALACE_IMPORT_ERROR is not None:
            return {
                "available": False,
                "palace_path": str(self.palace_dir),
                "error": str(_MEMPALACE_IMPORT_ERROR),
            }
        try:
            drawers = get_collection(str(self.palace_dir), create=False)
            closets = get_closets_collection(str(self.palace_dir), create=False)
            return {
                "available": True,
                "palace_path": str(self.palace_dir),
                "drawer_count": drawers.count(),
                "closet_count": closets.count(),
            }
        except Exception as error:  # pragma: no cover - depends on local state
            return {
                "available": False,
                "palace_path": str(self.palace_dir),
                "error": str(error),
            }

    def manifest(self) -> list[dict[str, Any]]:
        if self._manifest is None:
            rows = self._load_jsonl(self.manifest_path)
            self._private_paths = {
                r["vault_path"]
                for r in rows
                if r.get("private") or catalog.is_private_path(r["vault_path"])
            }
            self._manifest = [
                r for r in rows if self.private or r["vault_path"] not in self._private_paths
            ]
        return self._manifest

    def manifest_by_vault(self) -> dict[str, dict[str, Any]]:
        if self._manifest_by_vault is None:
            self._manifest_by_vault = {record["vault_path"]: record for record in self.manifest()}
        return self._manifest_by_vault

    def lookup(self) -> dict[str, dict[str, Any]]:
        if self._lookup is None:
            lookup: dict[str, dict[str, Any]] = {}
            for record in self.manifest():
                for key in self.record_lookup_keys(record):
                    lookup.setdefault(key, record)
            self._lookup = lookup
        return self._lookup

    def records_by_export_name(self) -> dict[str, list[dict[str, Any]]]:
        if self._records_by_export_name is None:
            mapping: dict[str, list[dict[str, Any]]] = {}
            for record in self.manifest():
                export_name = Path(record["export_path"]).name
                mapping.setdefault(export_name, []).append(record)
            self._records_by_export_name = mapping
        return self._records_by_export_name

    def records_by_export_abs_path(self) -> dict[str, dict[str, Any]]:
        if self._records_by_export_abs_path is None:
            self._records_by_export_abs_path = {
                str((self.output_dir / record["export_path"]).resolve()): record
                for record in self.manifest()
            }
        return self._records_by_export_abs_path

    def edges(self) -> list[dict[str, Any]]:
        if self._edge_cache is None:
            edges = [
                e
                for e in self._load_jsonl(self.edges_path)
                if self.visible_ref(e["source"]) and self.visible_ref(e["target"])
            ]
            for edge in edges:
                edge["source_canonical"] = self.canonical_entity_key(edge["source"])
                edge["target_canonical"] = self.canonical_entity_key(edge["target"])
            self._edge_cache = edges
        return self._edge_cache

    def status_summary(self) -> dict[str, Any]:
        if self._status_summary is None:
            self._status_summary = self._load_json(self.summary_path)
        return self._status_summary

    def note_body(self, vault_path: str) -> str:
        if vault_path not in self.manifest_by_vault():
            raise AdapterError("页面不可用")
        if vault_path not in self._body_cache:
            note_path = self.vault_root / vault_path
            if not note_path.exists():
                raise AdapterError(f"找不到页面：{vault_path}")
            text = note_path.read_text(encoding="utf-8")
            _, body = parse_frontmatter(text)
            self._body_cache[vault_path] = body.strip()
        return self._body_cache[vault_path]

    def note_sections(self, vault_path: str) -> dict[str, str]:
        if vault_path not in self._sections_cache:
            self._sections_cache[vault_path] = parse_markdown_sections(self.note_body(vault_path))
        return self._sections_cache[vault_path]

    def require_record(self, value: str) -> dict[str, Any]:
        record = self.resolve_record(value)
        if record is None:
            raise AdapterError(f"找不到记录：{value}")
        return record

    def resolve_record(self, value: str) -> dict[str, Any] | None:
        normalized = normalize_lookup_key(value)
        if not normalized:
            return None
        return self.lookup().get(normalized)

    def record_suggestions(self, value: str, limit: int = 5) -> list[dict[str, Any]]:
        normalized = normalize_lookup_key(value)
        if not normalized:
            return []
        candidates: list[tuple[int, dict[str, Any]]] = []
        for record in self.manifest():
            fields = [
                record["vault_path"],
                record["note_name"],
                record["title"],
                *record.get("aliases", []),
            ]
            field_values = [normalize_lookup_key(field) for field in fields if field]
            score = 0
            for field in field_values:
                if normalized == field:
                    score = max(score, 100)
                elif normalized in field:
                    score = max(score, 80)
                elif field in normalized:
                    score = max(score, 60)
            if score > 0:
                candidates.append((score, record))
        candidates.sort(key=lambda item: (item[0], item[1]["title"]), reverse=True)
        return [self.brief_record(record) for _, record in candidates[:limit]]

    def canonical_entity_key(self, value: str) -> str:
        record = self.resolve_record(value)
        if record is not None:
            return record["vault_path"]
        return normalize_lookup_key(value)

    def edge_view(self, edge: dict[str, Any], direction: str) -> dict[str, Any]:
        if direction == "outgoing":
            other_raw = edge["target"]
            other_record = self.resolve_record(edge["target"])
            return {
                "relation": edge["relation"],
                "target": other_raw,
                "target_resolved": self.brief_record(other_record) if other_record else None,
            }
        other_raw = edge["source"]
        other_record = self.resolve_record(edge["source"])
        return {
            "relation": edge["relation"],
            "source": other_raw,
            "source_resolved": self.brief_record(other_record) if other_record else None,
        }

    def brief_record(self, record: dict[str, Any] | None) -> dict[str, Any] | None:
        if record is None:
            return None
        return {
            "vault_path": record["vault_path"],
            "export_path": record["export_path"],
            "title": record["title"],
            "type": record.get("type"),
            "status": record.get("status"),
            "room": record.get("room"),
        }

    def _semantic_hits(
        self,
        *,
        query: str,
        room: str | None,
        note_type: str | None,
        status: str | None,
        limit: int,
        max_distance: float,
    ) -> dict[str, Any]:
        if _MEMPALACE_IMPORT_ERROR is not None:
            return {
                "backend": {"available": False, "error": str(_MEMPALACE_IMPORT_ERROR)},
                "hits": [],
                "dropped_non_page_hits": 0,
            }

        try:
            raw = search_memories(
                query=query,
                palace_path=str(self.palace_dir),
                wing=self.wing,
                room=room,
                n_results=limit,
                max_distance=max_distance,
            )
        except Exception as error:  # pragma: no cover - depends on local state
            return {
                "backend": {"available": False, "error": str(error)},
                "hits": [],
                "dropped_non_page_hits": 0,
            }

        hits: list[dict[str, Any]] = []
        dropped_non_page_hits = 0
        for raw_hit in raw.get("results", []):
            record = self._resolve_semantic_record(raw_hit)
            if record is None:
                dropped_non_page_hits += 1
                continue
            if not self._record_matches_filters(record, room=room, note_type=note_type, status=status):
                continue
            similarity = float(raw_hit.get("similarity") or 0.0)
            hits.append(
                {
                    "_key": record["vault_path"],
                    "vault_path": record["vault_path"],
                    "export_path": record["export_path"],
                    "title": record["title"],
                    "type": record.get("type"),
                    "status": record.get("status"),
                    "room": record.get("room"),
                    "matched_via": {"semantic"},
                    "semantic_similarity": similarity,
                    "semantic_distance": raw_hit.get("distance"),
                    "matched_strategy": raw_hit.get("matched_via"),
                    "snippet": self.library.read(record["vault_path"])["summary"],
                    "rank_score": similarity * 100,
                }
            )

        hits.sort(key=lambda item: item.get("semantic_similarity") or 0.0, reverse=True)
        return {
            "backend": {"available": True, "raw_total": len(raw.get("results", []))},
            "hits": hits,
            "dropped_non_page_hits": dropped_non_page_hits,
        }

    def _resolve_semantic_record(self, raw_hit: dict[str, Any]) -> dict[str, Any] | None:
        source_file = str(raw_hit.get("source_file") or "")
        if not source_file:
            return None

        resolved_path = str(Path(source_file).resolve())
        exact = self.records_by_export_abs_path().get(resolved_path)
        if exact is not None:
            return exact

        source_name = Path(source_file).name
        if not source_name:
            return None
        candidates = self.records_by_export_name().get(source_name, [])
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            room = raw_hit.get("room")
            if room is not None:
                room_matches = [candidate for candidate in candidates if candidate.get("room") == room]
                if len(room_matches) == 1:
                    return room_matches[0]
        return None

    def _merge_search_hit(self, merged: dict[str, dict[str, Any]], hit: dict[str, Any]) -> None:
        key = hit["_key"]
        current = merged.get(key)
        if current is None:
            merged[key] = {
                **hit,
                "matched_via": set(hit.get("matched_via", [])),
                "keyword_score": hit.get("keyword_score"),
                "semantic_similarity": hit.get("semantic_similarity"),
                "semantic_distance": hit.get("semantic_distance"),
                "matched_strategy": hit.get("matched_strategy"),
            }
            return

        current["matched_via"].update(hit.get("matched_via", []))
        current["rank_score"] = max(
            float(current.get("rank_score") or 0.0), float(hit.get("rank_score") or 0.0)
        ) + min(
            float(hit.get("rank_score") or 0.0),
            25.0,
        )
        if hit.get("keyword_score") is not None:
            current["keyword_score"] = max(
                float(current.get("keyword_score") or 0.0), float(hit["keyword_score"])
            )
        if hit.get("semantic_similarity") is not None and (
            current.get("semantic_similarity") is None
            or float(hit["semantic_similarity"]) > float(current["semantic_similarity"])
        ):
            current["semantic_similarity"] = hit["semantic_similarity"]
            current["semantic_distance"] = hit.get("semantic_distance")
            current["matched_strategy"] = hit.get("matched_strategy")
        if current.get("snippet") is None and hit.get("snippet") is not None:
            current["snippet"] = hit["snippet"]

    def _record_matches_filters(
        self,
        record: dict[str, Any],
        *,
        room: str | None,
        note_type: str | None,
        status: str | None,
    ) -> bool:
        if room is not None and str(record.get("room") or "").lower() != room.lower():
            return False
        if note_type is not None and str(record.get("type") or "").lower() != note_type.lower():
            return False
        if status is not None and str(record.get("status") or "").lower() != status.lower():
            return False
        return True

    def record_lookup_keys(self, record: dict[str, Any]) -> set[str]:
        keys = {
            normalize_lookup_key(record["vault_path"]),
            normalize_lookup_key(str(Path(record["vault_path"]).with_suffix(""))),
            normalize_lookup_key(record["note_name"]),
            normalize_lookup_key(record["title"]),
            normalize_lookup_key(record["export_path"]),
        }
        if record["vault_path"].startswith("wiki/"):
            keys.add(normalize_lookup_key(str(Path(record["vault_path"]).relative_to("wiki"))))
            keys.add(
                normalize_lookup_key(str(Path(record["vault_path"]).relative_to("wiki").with_suffix("")))
            )
        for alias in record.get("aliases", []):
            keys.add(normalize_lookup_key(alias))
        return {key for key in keys if key}

    def _load_jsonl(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            raise AdapterError(
                f"缺少导出产物：{path}。请先运行 `python tools/mempalace/index-vault.py export`"
            )
        records = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))
        return records

    def _load_json(self, path: Path) -> dict[str, Any]:
        if not path.exists():
            raise AdapterError(
                f"缺少导出产物：{path}。请先运行 `python tools/mempalace/index-vault.py export`"
            )
        return json.loads(path.read_text(encoding="utf-8"))


def build_parser() -> argparse.ArgumentParser:
    vault_root = SecondBrainAdapter.default_vault_root()
    output_dir = vault_root / "tmp" / "mempalace-export"
    palace_dir = vault_root / "tmp" / "mempalace-palace"

    parser = argparse.ArgumentParser(
        description="Second-brain read-only adapter on top of MemPalace export artifacts."
    )
    parser.add_argument("--vault-root", default=str(vault_root), help="Vault root directory")
    parser.add_argument("--output-dir", default=str(output_dir), help="Export directory path")
    parser.add_argument("--palace-dir", default=str(palace_dir), help="MemPalace directory path")
    parser.add_argument("--wing", default="second-brain", help="Fixed wing name for second-brain queries")

    parser.add_argument(
        "--private", action="store_true", help="Allow private diary records for this local process"
    )
    parser.add_argument("--lexical", action="store_true", help="Skip semantic ranking")
    subparsers = parser.add_subparsers(dest="command", required=True)

    search_parser = subparsers.add_parser("search", help="Search second-brain pages")
    search_parser.add_argument("query", help="Search query")
    search_parser.add_argument("--limit", type=int, default=5, help="Maximum results")
    search_parser.add_argument(
        "--role", help="Filter by project, daily, decision, knowledge, review, source, diary or evidence"
    )
    search_parser.add_argument("--room", help="Filter by room")
    search_parser.add_argument("--type", dest="note_type", help="Filter by note type")
    search_parser.add_argument("--status", help="Filter by lifecycle status")
    search_parser.add_argument("--max-distance", type=float, default=1.5, help="Semantic max distance")

    subparsers.add_parser("wake_up", help="Load second-brain wake-up context")
    subparsers.add_parser("status", help="Load second-brain maintenance status")

    kg_parser = subparsers.add_parser("kg_query", help="Query exported knowledge-graph edges")
    kg_parser.add_argument("entity", help="Page path, title, slug, or unresolved link token")
    kg_parser.add_argument("--direction", default="both", choices=["outgoing", "incoming", "both"])
    kg_parser.add_argument("--relation", help="Optional relation filter")
    kg_parser.add_argument("--limit", type=int, default=50, help="Maximum edges per direction")

    subparsers.add_parser("home", help="Projects, decisions and recent briefs")
    read_parser = subparsers.add_parser("read", help="Read a single indexed wiki page, with provenance")
    read_parser.add_argument("page")
    time_parser = subparsers.add_parser("timeline", help="Evidence available by date")
    time_parser.add_argument("--as-of")
    time_parser.add_argument("--since")
    time_parser.add_argument("--project")
    time_parser.add_argument("--kind")
    time_parser.add_argument("--limit", type=int, default=80)
    resume_parser = subparsers.add_parser("resume", help="Recover a project and its decisions")
    resume_parser.add_argument("project")
    resume_parser.add_argument("--as-of")
    review_parser = subparsers.add_parser("review", help="Group 7 or 30 days of archived issues")
    review_parser.add_argument("--days", type=int, choices=(7, 30), default=7)
    review_parser.add_argument("--end")
    mcp_parser = subparsers.add_parser("mcp-server", help="Run the read-only MCP wrapper")
    mcp_parser.add_argument(
        "--inbox",
        action="store_true",
        help="Also offer daily summaries, project progress and past AI answers. Never diaries.",
    )
    return parser


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    match = FRONTMATTER_PATTERN.match(text)
    if not match:
        return {}, text
    metadata = yaml.safe_load(match.group(1)) or {}
    return metadata, text[match.end() :]


def parse_markdown_sections(body: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    stack: list[tuple[int, str]] = []
    current_path: str | None = None
    current_lines: list[str] = []

    for line in body.splitlines():
        match = HEADING_PATTERN.match(line)
        if match:
            if current_path is not None:
                sections[current_path] = "\n".join(current_lines).strip()
            level = len(match.group(1))
            title = match.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            current_path = "::".join(item[1] for item in stack)
            current_lines = []
            continue
        if current_path is not None:
            current_lines.append(line)

    if current_path is not None:
        sections[current_path] = "\n".join(current_lines).strip()
    return sections


def extract_list_items(text: str) -> list[str]:
    items: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("- "):
            items.append(stripped[2:].strip())
    return items


def normalize_lookup_key(value: str) -> str:
    value = value.strip()
    if value.startswith("[[") and value.endswith("]]"):
        value = value[2:-2]
    value = value.split("|", 1)[0]
    value = value.split("#", 1)[0]
    value = value.split("^", 1)[0]
    return value.strip().replace("\\", "/").removesuffix(".md").lower()


def _with_newer(adapter: SecondBrainAdapter, *pages: dict[str, Any]) -> list[dict[str, Any]]:
    """On this Mac's own command line, a project page says what happened after it was written."""
    import progress

    newer = progress.newer(adapter.vault_root, adapter.library)
    return [{"newer": newer[p["vault_path"]], **p} if p["vault_path"] in newer else p for p in pages]


def execute_cli_command(adapter: SecondBrainAdapter, args: argparse.Namespace) -> dict[str, Any]:
    if args.command == "search":
        found = adapter.search(
            query=args.query,
            limit=args.limit,
            room=args.room,
            note_type=args.note_type,
            status=args.status,
            max_distance=args.max_distance,
            role=args.role,
        )
        return {**found, "results": _with_newer(adapter, *found["results"])}
    if args.command == "wake_up":
        return adapter.wake_up()
    if args.command == "status":
        return adapter.status()
    if args.command == "kg_query":
        return adapter.kg_query(
            entity=args.entity,
            direction=args.direction,
            relation=args.relation,
            limit=args.limit,
        )
    if args.command == "home":
        found = adapter.library.home()
        return {**found, "projects": _with_newer(adapter, *found["projects"])}
    if args.command == "read":
        return _with_newer(adapter, adapter.library.read(args.page))[0]
    if args.command == "timeline":
        return adapter.library.timeline(args.as_of, args.since, args.project, args.kind, args.limit)
    if args.command == "resume":
        found = adapter.library.resume(args.project, args.as_of)
        return found if args.as_of else _with_newer(adapter, found)[0]
    if args.command == "review":
        return adapter.library.review(args.days, args.end)
    raise AdapterError(f"不支持的命令：{args.command}")


def _restore_stdout() -> None:
    global _REAL_STDOUT_FD
    if _REAL_STDOUT_FD is not None:
        try:
            os.dup2(_REAL_STDOUT_FD, 1)
            os.close(_REAL_STDOUT_FD)
        except OSError:
            pass
        _REAL_STDOUT_FD = None
    sys.stdout = _REAL_STDOUT
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def build_tool_registry(adapter: SecondBrainAdapter) -> dict[str, dict[str, Any]]:
    def spec(desc, func, fields, required=()):
        return {
            "description": desc,
            "handler": func,
            "input_schema": {
                "type": "object",
                "properties": {
                    name: {"type": "integer" if name in ("limit", "days") else "string"}
                    for name in fields
                },
                "required": list(required),
                "additionalProperties": False,
            },
        }

    return {
        "home": spec("List current projects, reviews and decisions.", adapter.library.home, []),
        "read_page": spec(
            "Read one indexed wiki note and see its evidence. No raw files.",
            adapter.library.read,
            ["page"],
            ["page"],
        ),
        "timeline": spec(
            "Return recorded milestones supported by evidence available at as_of (YYYY-MM-DD).",
            adapter.library.timeline,
            ["as_of", "since", "project", "kind", "limit"],
        ),
        "resume": spec(
            "Resume a project by id. With as_of, returns historical evidence only.",
            adapter.library.resume,
            ["project", "as_of"],
            ["project"],
        ),
        "review": spec(
            "Review archived issue excerpts from the last 7 or 30 days ending on end.",
            adapter.library.review,
            ["days", "end"],
        ),
        "search": {
            "description": "Search local Chinese and English notes with full text and optional on-device vectors.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "limit": {
                        "type": "integer",
                        "description": "Maximum results",
                        "minimum": 1,
                        "maximum": 100,
                    },
                    "role": {
                        "type": "string",
                        "description": "project, decision, daily, knowledge, review or source",
                    },
                    "room": {"type": "string", "description": "Optional room filter"},
                    "type": {"type": "string", "description": "Optional note type filter"},
                    "status": {"type": "string", "description": "Optional lifecycle status filter"},
                    "max_distance": {"type": "number", "description": "Maximum semantic distance"},
                },
                "required": ["query"],
            },
            "handler": lambda **kwargs: adapter.search(
                query=str(kwargs.get("query", "")),
                limit=int(kwargs.get("limit", 5)),
                room=kwargs.get("room"),
                role=kwargs.get("role"),
                note_type=kwargs.get("type"),
                status=kwargs.get("status"),
                max_distance=float(kwargs.get("max_distance", 1.5)),
            ),
        },
        "wake_up": {
            "description": "Load the second-brain wake-up page plus recent status context.",
            "input_schema": {"type": "object", "properties": {}},
            "handler": lambda **kwargs: adapter.wake_up(),
        },
        "kg_query": {
            "description": "Query exported second-brain graph edges by page, title, slug, or unresolved token.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "entity": {
                        "type": "string",
                        "description": "Page path, title, slug, or unresolved token",
                    },
                    "direction": {
                        "type": "string",
                        "description": "outgoing, incoming, or both",
                        "enum": ["outgoing", "incoming", "both"],
                    },
                    "relation": {"type": "string", "description": "Optional relation filter"},
                    "limit": {
                        "type": "integer",
                        "description": "Maximum edges per direction",
                        "minimum": 1,
                        "maximum": 100,
                    },
                },
                "required": ["entity"],
            },
            "handler": lambda **kwargs: adapter.kg_query(
                entity=str(kwargs.get("entity", "")),
                direction=str(kwargs.get("direction", "both")),
                relation=kwargs.get("relation"),
                limit=int(kwargs.get("limit", 50)),
            ),
        },
        "status": {
            "description": "Load lifecycle summary, maintenance queues, and index health for second-brain.",
            "input_schema": {"type": "object", "properties": {}},
            "handler": lambda **kwargs: adapter.status(),
        },
    }


def handle_mcp_request(
    adapter: SecondBrainAdapter,
    tools: dict[str, dict[str, Any]],
    request: dict[str, Any],
    guide=None,
) -> dict[str, Any] | None:
    method = request.get("method") or ""
    params = request.get("params") or {}
    req_id = request.get("id")

    if method == "initialize":
        client_version = params.get("protocolVersion", SUPPORTED_PROTOCOL_VERSIONS[-1])
        negotiated = (
            client_version
            if client_version in SUPPORTED_PROTOCOL_VERSIONS
            else SUPPORTED_PROTOCOL_VERSIONS[0]
        )
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "second-brain-mempalace", "version": "2.2.0"},
                **({"instructions": guide()} if guide else {}),
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method.startswith("notifications/"):
        return None
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": name,
                        "description": spec["description"],
                        "inputSchema": spec["input_schema"],
                    }
                    for name, spec in tools.items()
                ]
            },
        }
    if method == "tools/call":
        tool_name = params.get("name")
        tool_args = params.get("arguments") or {}
        if tool_name not in tools:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
            }
        schema_props = tools[tool_name]["input_schema"].get("properties", {})
        filtered_args = {key: value for key, value in tool_args.items() if key in schema_props}
        try:
            adapter.reload_if_changed()
            result = tools[tool_name]["handler"](**filtered_args)
        except (AdapterError, ValueError) as error:
            result = {"error": str(error)}
        except Exception as error:  # pragma: no cover - safety net for MCP
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(error)},
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]
            },
        }
    if req_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Unknown method: {method}"},
    }


def serve_mcp(adapter: SecondBrainAdapter, inbox: bool = False) -> int:
    if inbox and adapter.private:
        raise ValueError("汇总接口不和私人日记一起开放。")
    _restore_stdout()
    tools = build_tool_registry(adapter)
    guide = None
    if inbox:
        from inbox_tools import InboxTools

        extra = InboxTools(adapter.vault_root, adapter.library)
        tools |= extra.registry()
        guide = extra.opening
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                raise ValueError()
            response = handle_mcp_request(adapter, tools, request, guide)
        except (ValueError, TypeError, AttributeError):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Invalid request"},
            }
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    adapter = SecondBrainAdapter.from_args(args)

    if args.command == "mcp-server":
        try:
            return serve_mcp(adapter, args.inbox)
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 1

    _restore_stdout()
    try:
        result = execute_cli_command(adapter, args)
    except (AdapterError, ValueError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
