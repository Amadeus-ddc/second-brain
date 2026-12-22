from __future__ import annotations

import argparse
import json
import os
from workspace import ROOT
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog

ALLOWED_STATUS = {"draft", "active", "stale", "superseded", "archived"}
FRONTMATTER_PATTERN = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)
WIKILINK_PATTERN = re.compile(r"\[\[([^\]]+)\]\]")
TARGET_GLOBS = [
    "wiki/sources/*.md",
    "wiki/topics/*.md",
    "wiki/concepts/*.md",
    "wiki/derived/*.md",
    "wiki/diary/*.md",
    "wiki/decisions/*.md",
    "wiki/index.md",
    "wiki/log.md",
    "wiki/*/README.md",
]


@dataclass
class Wikilink:
    raw: str
    target: str
    alias: str | None
    resolved_path: str | None


@dataclass
class NoteRecord:
    vault_path: str
    export_path: str
    wing: str
    room: str
    note_name: str
    title: str
    note_type: str
    status: str | None
    created: str | None
    updated: str | None
    review_after: str | None
    entity_type: str | None
    derived_type: str | None
    raw_path: str | None
    sources: list[str]
    based_on: list[str]
    topics: list[str]
    concepts: list[str]
    supersedes: list[str]
    superseded_by: list[str]
    aliases: list[str]
    wikilinks: list[Wikilink]
    unresolved_wikilinks: list[str]
    body: str
    private: bool
    extra: dict[str, Any]


def build_parser() -> argparse.ArgumentParser:
    vault_root = default_vault_root()
    output_dir = vault_root / "tmp" / "mempalace-export"
    palace_dir = vault_root / "tmp" / "mempalace-palace"

    parser = argparse.ArgumentParser(
        description="Export second-brain wiki content into a MemPalace-friendly single-direction index."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    export_parser = subparsers.add_parser(
        "export", help="Build normalized export files and JSON artifacts"
    )
    add_common_arguments(export_parser, vault_root, output_dir, palace_dir)

    smoke_parser = subparsers.add_parser("smoke-test", help="Run export and validate generated artifacts")
    add_common_arguments(smoke_parser, vault_root, output_dir, palace_dir)

    mine_parser = subparsers.add_parser("mine", help="Build export files and index them into MemPalace")
    add_common_arguments(mine_parser, vault_root, output_dir, palace_dir)
    mine_parser.add_argument(
        "--skip-init",
        action="store_true",
        help="Skip `mempalace init` and only run `mempalace mine`.",
    )

    return parser


def add_common_arguments(
    parser: argparse.ArgumentParser,
    vault_root: Path,
    output_dir: Path,
    palace_dir: Path,
) -> None:
    parser.add_argument(
        "--vault-root",
        default=str(vault_root),
        help="Vault root directory. Defaults to this script's repository root.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(output_dir),
        help="Directory for generated MemPalace export files.",
    )
    parser.add_argument(
        "--palace-dir",
        default=str(palace_dir),
        help="MemPalace storage directory used by the `mine` command.",
    )
    parser.add_argument(
        "--wing",
        default="second-brain",
        help="Wing name used when indexing the export directory into MemPalace.",
    )
    parser.add_argument(
        "--keep-output",
        action="store_true",
        help="Keep existing output files instead of cleaning the export directory first.",
    )


def default_vault_root() -> Path:
    return ROOT


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    match = FRONTMATTER_PATTERN.match(text)
    if not match:
        return {}, text

    frontmatter_raw = match.group(1)
    metadata = yaml.safe_load(frontmatter_raw) or {}
    body = text[match.end() :]
    return metadata, body


def normalize_scalar(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip() or None


def normalize_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        items = value
    else:
        items = [value]
    normalized: list[str] = []
    for item in items:
        scalar = normalize_scalar(item)
        if scalar is not None:
            normalized.append(scalar)
    return normalized


def extract_wikilinks(body: str) -> list[tuple[str, str, str | None]]:
    matches: list[tuple[str, str, str | None]] = []
    for raw in WIKILINK_PATTERN.findall(body):
        target_text, alias = split_link_target(raw)
        matches.append((raw, target_text, alias))
    return matches


def split_link_target(raw: str) -> tuple[str, str | None]:
    target_text, _, alias = raw.partition("|")
    target_text = target_text.strip()
    alias_value = alias.strip() or None
    anchor_free = target_text.split("#", 1)[0].split("^", 1)[0].strip()
    return anchor_free, alias_value


def derive_export_location(vault_path: str) -> tuple[str, str]:
    relative = Path(vault_path)
    parts = relative.parts

    if len(parts) >= 3 and parts[0] == "wiki" and parts[-1] == "README.md":
        room_name = parts[1]
        return "navigation", f"navigation/{room_name}-readme.md"

    if (
        len(parts) >= 3
        and parts[0] == "wiki"
        and parts[1] in {"sources", "topics", "concepts", "derived", "diary", "decisions"}
    ):
        room = parts[1]
        return room, f"{room}/{relative.name}"

    if vault_path == "wiki/index.md":
        return "navigation", "navigation/index.md"

    if vault_path == "wiki/log.md":
        return "events", "events/log.md"

    raise ValueError(f"Unsupported vault path for export: {vault_path}")


def read_target_files(vault_root: Path) -> list[Path]:
    paths: list[Path] = []
    for pattern in TARGET_GLOBS:
        paths.extend(vault_root.glob(pattern))
    paths = sorted(set(paths))
    for path in paths:
        if (
            path.is_symlink()
            or path.resolve() != path.absolute()
            or not path.resolve().is_relative_to(vault_root.resolve())
        ):
            raise ValueError(f"正式页含重定向，请核查 {path}")
    return paths


def load_records(vault_root: Path, wing: str) -> list[NoteRecord]:
    vault_root = vault_root.resolve()
    provisional: list[dict[str, Any]] = []
    for path in read_target_files(vault_root):
        text = path.read_text(encoding="utf-8")
        metadata, body = parse_frontmatter(text)
        vault_path = path.relative_to(vault_root).as_posix()
        room, export_path = derive_export_location(vault_path)
        aliases = normalize_list(metadata.get("aliases"))
        note_name = path.stem
        title = normalize_scalar(metadata.get("title")) or note_name.replace("-", " ")
        note_type = normalize_scalar(metadata.get("type")) or infer_note_type(vault_path, room)
        scopes = normalize_list(metadata.get("tags"))
        access = metadata.get("visibility", "local")
        if access not in {"local", "private"}:
            raise ValueError(f"无效 visibility {path}")
        private = (
            catalog.is_private_path(vault_path)
            or access == "private"
            or metadata.get("source_type") == "audio"
            or bool(set(scopes) & {"diary", "daily-diary", "private"})
        )
        extra = {
            key: normalize_scalar(metadata.get(key))
            for key in ("summary", "project", "next_step", "date", "source_type", "url")
            if metadata.get(key)
        }
        extra.update(
            tags=scopes,
            questions=normalize_list(metadata.get("questions")),
            milestones=json.loads(json.dumps(metadata.get("milestones") or [], default=str)),
        )
        refs = normalize_list(metadata.get("sources"))
        raw_values = normalize_list(metadata.get("raw_path") or metadata.get("raw"))
        raw = raw_values[0] if len(raw_values) == 1 else None
        if not raw and room == "sources":
            existing = {resolve_reference(v, vault_path, vault_root) for v in refs}
            matches = [v for v in existing if v.startswith("raw/") and (vault_root / v).is_file()]
            if len(matches) == 1:
                raw = matches[0]
        if raw:
            raw = resolve_reference(str(raw), vault_path, vault_root)
        if any(
            catalog.is_private_path(ref) and ref.startswith("raw/")
            for ref in [raw or "", *resolve_path_list(refs, vault_path, vault_root)]
        ):
            private = True
        provisional.append(
            {
                "path": path,
                "vault_path": vault_path,
                "export_path": export_path,
                "wing": wing,
                "room": room,
                "note_name": note_name,
                "title": title,
                "note_type": note_type,
                "status": normalize_scalar(metadata.get("status")),
                "created": normalize_scalar(metadata.get("created")),
                "updated": normalize_scalar(metadata.get("updated")),
                "review_after": normalize_scalar(metadata.get("review_after")),
                "entity_type": normalize_scalar(metadata.get("entity_type")),
                "derived_type": normalize_scalar(metadata.get("derived_type")),
                "raw_path": raw,
                "private": private,
                "extra": extra,
                "sources": normalize_list(metadata.get("sources")),
                "based_on": normalize_list(metadata.get("based_on")),
                "topics": normalize_list(metadata.get("topics")),
                "concepts": normalize_list(metadata.get("concepts")),
                "supersedes": normalize_list(metadata.get("supersedes")),
                "superseded_by": normalize_list(metadata.get("superseded_by")),
                "aliases": aliases,
                "body": body.strip(),
                "wikilinks_raw": extract_wikilinks(body),
            }
        )

    lookup = build_note_lookup(provisional)
    records = [finalize_record(entry, lookup, vault_root) for entry in provisional]
    # Only a unique, explicit source→archive mapping can turn a capture into a source-page link.
    archive_map = defaultdict(list)
    for record in records:
        if record.room == "sources":
            for ref in {record.raw_path, *record.sources}:
                if ref and ref.startswith(("raw/", "inbox/")):
                    archive_map[ref].append(record.vault_path)
    for record in records:
        for link in record.wikilinks:
            if link.resolved_path is not None:
                continue
            target = link.target.strip()
            if not re.match(r"^(?:\.\./)*(?:raw|inbox)/", target):
                continue
            ref = resolve_reference(
                target if target.endswith(".md") else target + ".md", record.vault_path, vault_root
            )
            if len(archive_map[ref]) == 1:
                link.resolved_path = archive_map[ref][0]
                record.unresolved_wikilinks.remove(link.raw)
        # Existing non-wiki files can open in Obsidian. Do not ingest them as evidence.
        for link in record.wikilinks:
            if link.resolved_path or not link.target.startswith(
                ("inbox/web/", "attachments/audio/daily-briefs/")
            ):
                continue
            path = vault_root / link.target
            if not path.suffix:
                path = path.with_suffix(".md")
            if path.is_file() and path.resolve() == path and path.suffix in {".md", ".mp3"}:
                record.extra.setdefault("attachments", {})[link.raw] = path.relative_to(
                    vault_root
                ).as_posix()
    return records


def infer_note_type(vault_path: str, room: str) -> str:
    if room == "events":
        return "log"
    if room == "navigation":
        return "navigation"
    return Path(vault_path).parent.name.rstrip("s")


def build_note_lookup(provisional: list[dict[str, Any]]) -> dict[str, str]:
    candidates: dict[str, set[str]] = defaultdict(set)
    for entry in provisional:
        vault_path = entry["vault_path"]
        path_without_suffix = str(Path(vault_path).with_suffix(""))
        wiki_relative_without_suffix = str(Path(vault_path).relative_to("wiki").with_suffix(""))
        keys = {
            normalize_lookup_key(path_without_suffix),
            normalize_lookup_key(wiki_relative_without_suffix),
            normalize_lookup_key(entry["note_name"]),
            normalize_lookup_key(entry["title"]),
        }
        for alias in entry["aliases"]:
            keys.add(normalize_lookup_key(alias))
        for key in keys:
            if key:
                candidates[key].add(vault_path)

    resolved: dict[str, str] = {}
    for key, matches in candidates.items():
        if len(matches) == 1:
            resolved[key] = next(iter(matches))
    return resolved


def normalize_lookup_key(value: str) -> str:
    return value.strip().replace("\\", "/").removesuffix(".md").lower()


def finalize_record(entry: dict[str, Any], lookup: dict[str, str], vault_root: Path) -> NoteRecord:
    wikilinks: list[Wikilink] = []
    unresolved: list[str] = []
    for raw, target, alias in entry["wikilinks_raw"]:
        relative = posixpath.normpath(posixpath.join(posixpath.dirname(entry["vault_path"]), target))
        resolved_path = (
            lookup.get(normalize_lookup_key(relative))
            if target.startswith(("../", "./"))
            else resolve_wikilink_target(target, lookup)
        )
        if resolved_path is None:
            unresolved.append(raw)
        wikilinks.append(Wikilink(raw=raw, target=target, alias=alias, resolved_path=resolved_path))

    record = NoteRecord(
        vault_path=entry["vault_path"],
        export_path=entry["export_path"],
        wing=entry["wing"],
        room=entry["room"],
        note_name=entry["note_name"],
        title=entry["title"],
        note_type=entry["note_type"],
        status=entry["status"],
        created=entry["created"],
        updated=entry["updated"],
        review_after=entry["review_after"],
        entity_type=entry["entity_type"],
        derived_type=entry["derived_type"],
        raw_path=entry["raw_path"],
        sources=resolve_path_list(entry["sources"], entry["vault_path"], vault_root),
        based_on=resolve_path_list(entry["based_on"], entry["vault_path"], vault_root),
        topics=resolve_path_list(entry["topics"], entry["vault_path"], vault_root),
        concepts=resolve_path_list(entry["concepts"], entry["vault_path"], vault_root),
        supersedes=resolve_path_list(entry["supersedes"], entry["vault_path"], vault_root),
        superseded_by=resolve_path_list(entry["superseded_by"], entry["vault_path"], vault_root),
        aliases=entry["aliases"],
        wikilinks=wikilinks,
        unresolved_wikilinks=unresolved,
        body=entry["body"],
        private=entry["private"],
        extra=entry["extra"],
    )
    return record


def resolve_wikilink_target(target: str, lookup: dict[str, str]) -> str | None:
    normalized = normalize_lookup_key(target)
    if not normalized:
        return None

    candidates = [normalized]
    if not normalized.startswith("wiki/"):
        candidates.append(f"wiki/{normalized}")
    for candidate in candidates:
        if candidate in lookup:
            return lookup[candidate]
    return None


def resolve_path_list(values: list[str], source_path: str, vault_root: Path) -> list[str]:
    resolved: list[str] = []
    for value in values:
        resolved.append(resolve_reference(value, source_path, vault_root))
    return resolved


def resolve_reference(reference: str, source_path: str, vault_root: Path) -> str:
    ref = reference.strip().replace("\\", "/")
    if not ref or "://" in ref or ref.startswith("/"):
        return ref
    if "/" not in ref and not ref.endswith(".md"):
        return ref
    rootish = re.sub(r"^(?:\.\./)+(?=(?:inbox|raw|docs|wiki|tools)/)", "", ref)
    if rootish.startswith(("wiki/", "raw/", "tools/", "inbox/", "docs/", "attachments/")):
        target = posixpath.normpath(rootish)
    else:
        target = posixpath.normpath(posixpath.join(posixpath.dirname(source_path), ref))
    if target.startswith("../"):
        return ref
    if target.startswith("inbox/"):
        archive = "raw/" + target[len("inbox/") :]
        original, saved = vault_root / target, vault_root / archive
        if saved.is_file() and (
            not original.exists() or (original.is_file() and original.read_bytes() == saved.read_bytes())
        ):
            return archive
    return target


def export_records(records: list[NoteRecord], output_dir: Path, keep_output: bool) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)

    for record in records:
        export_path = output_dir / record.export_path
        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_text(build_export_markdown(record), encoding="utf-8")

    manifest_path = output_dir / "manifest.jsonl"
    with manifest_path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(build_manifest_record(record), ensure_ascii=False) + "\n")

    edges = build_edges(records)
    edges_path = output_dir / "kg-edges.jsonl"
    with edges_path.open("w", encoding="utf-8") as handle:
        for edge in edges:
            handle.write(json.dumps(edge, ensure_ascii=False) + "\n")

    summary = build_status_summary(records, edges)
    summary_path = output_dir / "status-summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "output_dir": output_dir,
        "manifest_path": manifest_path,
        "edges_path": edges_path,
        "summary_path": summary_path,
    }


def build_export_markdown(record: NoteRecord) -> str:
    metadata = {
        "vault_path": record.vault_path,
        "export_path": record.export_path,
        "wing": record.wing,
        "room": record.room,
        "type": record.note_type,
        "title": record.title,
        "status": record.status,
        "created": record.created,
        "updated": record.updated,
        "review_after": record.review_after,
        "entity_type": record.entity_type,
        "derived_type": record.derived_type,
        "raw_path": record.raw_path,
    }

    sections = [
        "## MemPalace Export Record",
        render_key_value_list(metadata),
        "## Relations",
        render_relation_section("sources", record.sources),
        render_relation_section("based_on", record.based_on),
        render_relation_section("topics", record.topics),
        render_relation_section("concepts", record.concepts),
        render_relation_section("supersedes", record.supersedes),
        render_relation_section("superseded_by", record.superseded_by),
        render_wikilinks_section(record),
        "## Original Note Body",
        record.body or "_No body content._",
    ]
    return "\n\n".join(sections).strip() + "\n"


def render_key_value_list(values: dict[str, str | None]) -> str:
    lines = []
    for key, value in values.items():
        lines.append(f"- **{key}**: {value or ''}")
    return "\n".join(lines)


def render_relation_section(label: str, values: list[str]) -> str:
    if not values:
        return f"### {label}\n- _None_"
    items = "\n".join(f"- {value}" for value in values)
    return f"### {label}\n{items}"


def render_wikilinks_section(record: NoteRecord) -> str:
    if not record.wikilinks:
        return "### wikilinks\n- _None_"

    lines = ["### wikilinks"]
    for link in record.wikilinks:
        resolved = link.resolved_path or "UNRESOLVED"
        alias = f" | alias={link.alias}" if link.alias else ""
        lines.append(f"- [[{link.raw}]] -> {resolved}{alias}")
    return "\n".join(lines)


def build_manifest_record(record: NoteRecord) -> dict[str, Any]:
    return {
        "vault_path": record.vault_path,
        "export_path": record.export_path,
        "wing": record.wing,
        "room": record.room,
        "note_name": record.note_name,
        "title": record.title,
        "type": record.note_type,
        "status": record.status,
        "created": record.created,
        "updated": record.updated,
        "review_after": record.review_after,
        "entity_type": record.entity_type,
        "derived_type": record.derived_type,
        "raw_path": record.raw_path,
        "sources": record.sources,
        "based_on": record.based_on,
        "topics": record.topics,
        "concepts": record.concepts,
        "supersedes": record.supersedes,
        "superseded_by": record.superseded_by,
        "aliases": record.aliases,
        "private": record.private,
        "details": record.extra,
        "wikilinks": [
            {
                "raw": link.raw,
                "target": link.target,
                "alias": link.alias,
                "resolved_path": link.resolved_path,
            }
            for link in record.wikilinks
        ],
        "unresolved_wikilinks": record.unresolved_wikilinks,
    }


def build_edges(records: list[NoteRecord]) -> list[dict[str, str]]:
    edges: list[dict[str, str]] = []
    for record in records:
        edges.extend(build_relation_edges(record.vault_path, "source_ref", record.sources))
        edges.extend(build_relation_edges(record.vault_path, "based_on", record.based_on))
        edges.extend(build_relation_edges(record.vault_path, "topic_ref", record.topics))
        edges.extend(build_relation_edges(record.vault_path, "concept_ref", record.concepts))
        edges.extend(build_relation_edges(record.vault_path, "supersedes", record.supersedes))
        edges.extend(build_relation_edges(record.vault_path, "superseded_by", record.superseded_by))
        wikilink_relation = "navigation_link" if record.room == "navigation" else "wikilink"
        for link in record.wikilinks:
            if link.resolved_path is not None:
                edges.append(
                    {
                        "source": record.vault_path,
                        "relation": wikilink_relation,
                        "target": link.resolved_path,
                    }
                )
            else:
                edges.append(
                    {
                        "source": record.vault_path,
                        "relation": "wikilink_unresolved",
                        "target": link.target,
                    }
                )
    return edges


def build_relation_edges(source: str, relation: str, targets: list[str]) -> list[dict[str, str]]:
    return [{"source": source, "relation": relation, "target": target} for target in targets]


def build_status_summary(records: list[NoteRecord], edges: list[dict[str, str]]) -> dict[str, Any]:
    status_counter = Counter(record.status or "missing" for record in records)
    room_counter = Counter(record.room for record in records)
    type_counter = Counter(record.note_type for record in records)
    due_for_review = []
    illegal_status = []
    unresolved_links = []
    for record in records:
        if record.status is not None and record.status not in ALLOWED_STATUS:
            illegal_status.append(record.vault_path)
        if record.review_after is not None:
            try:
                if date.fromisoformat(record.review_after) <= date.today():
                    due_for_review.append(record.vault_path)
            except ValueError:
                due_for_review.append(record.vault_path)
        if record.unresolved_wikilinks:
            unresolved_links.append(
                {
                    "vault_path": record.vault_path,
                    "links": record.unresolved_wikilinks,
                }
            )

    log_record = next((record for record in records if record.vault_path == "wiki/log.md"), None)
    recent_log_headings = extract_recent_log_headings(log_record.body if log_record else "")

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "total_records": len(records),
        "total_edges": len(edges),
        "by_room": dict(room_counter),
        "by_type": dict(type_counter),
        "by_status": dict(status_counter),
        "illegal_status_paths": illegal_status,
        "review_after_due": due_for_review,
        "wake_up_path": next(
            (
                record.vault_path
                for record in records
                if record.vault_path.endswith("second-brain-wake-up.md")
            ),
            None,
        ),
        "maintenance_dashboard_path": next(
            (
                record.vault_path
                for record in records
                if record.vault_path.endswith("second-brain-maintenance-dashboard.md")
            ),
            None,
        ),
        "recent_log_headings": recent_log_headings,
        "unresolved_wikilinks": unresolved_links,
    }


def extract_recent_log_headings(body: str) -> list[str]:
    parsed = []
    for pos, line in enumerate(body.splitlines()):
        if not line.startswith("## "):
            continue
        hit = re.search(r"(20\d\d-\d\d-\d\d)(?:[ T](\d\d:\d\d))?", line)
        if hit:
            parsed.append((hit[1], hit[2] or "00:00", pos, line[3:].strip()))
    return [row[-1] for row in sorted(parsed, reverse=True)[:5]]


def fingerprint(vault_root: Path):
    import hashlib

    h = hashlib.sha256()
    for path in read_target_files(vault_root):
        h.update(str(path.relative_to(vault_root)).encode())
        h.update(hashlib.sha256(path.read_bytes()).digest())
    for src in ("index-vault.py", "catalog.py", "semantic.py"):
        h.update(Path(__file__).with_name(src).read_bytes())
    return h.hexdigest()


@contextmanager
def staging(output, vault_root, keep):
    """Validate before switching directories. Never replace a user-selected non-export tree."""
    if output == vault_root or output in vault_root.parents or output.is_symlink():
        raise ValueError("导出目录不能指向知识库根目录或它的上层")
    if output.is_relative_to(vault_root) and output.relative_to(vault_root).parts[0] != "tmp":
        raise ValueError("库内导出只允许写入 tmp 的独立子目录")
    if output == vault_root / "tmp":
        raise ValueError("请选择 tmp 下的独立子目录")
    output.parent.mkdir(parents=True, exist_ok=True)
    with (output.parent / ("." + output.name + ".lock")).open("a+") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        with tempfile.TemporaryDirectory(prefix=".brain-build-", dir=output.parent) as temp:
            stage = Path(temp) / "new"
            stage.mkdir(mode=0o700)
            if output.exists() and any(output.iterdir()):
                manifest = output / "manifest.jsonl"
                if not manifest.is_file() or not (output / "status-summary.json").is_file():
                    raise ValueError("目录内包含非导出文件，请指定空的输出目录")
                old = {"manifest.jsonl", "kg-edges.jsonl", "status-summary.json", catalog.DB_NAME}
                old.update(
                    json.loads(row)["export_path"] for row in manifest.read_text().splitlines() if row
                )
                for item in output.rglob("*"):
                    if item.is_symlink():
                        raise ValueError(f"导出目录有链接 {item}")
                    if item.is_file() and (keep or item.relative_to(output).as_posix() not in old):
                        dest = stage / item.relative_to(output)
                        dest.parent.mkdir(exist_ok=True, parents=True)
                        shutil.copy2(item, dest)
            yield stage
            previous = Path(temp) / "previous"
            if output.exists():
                output.rename(previous)
            try:
                stage.rename(output)
            except BaseException:
                if previous.exists():
                    previous.rename(output)
                raise


def print_export_summary(records: list[NoteRecord], artifacts: dict[str, Path]) -> None:
    room_counter = Counter(record.room for record in records)
    type_counter = Counter(record.note_type for record in records)
    print(f"Exported {len(records)} records to {artifacts['output_dir']}")
    print("Rooms:")
    for room, count in sorted(room_counter.items()):
        print(f"  - {room}: {count}")
    print("Types:")
    for note_type, count in sorted(type_counter.items()):
        print(f"  - {note_type}: {count}")
    print("Artifacts:")
    for key, path in artifacts.items():
        if key == "output_dir":
            continue
        print(f"  - {key}: {path}")


def run_smoke_tests(records: list[NoteRecord], artifacts: dict[str, Path], vault_root: Path) -> int:
    counts_expected = {
        "sources": len(
            [path for path in vault_root.glob("wiki/sources/*.md") if path.name != "README.md"]
        ),
        "topics": len([path for path in vault_root.glob("wiki/topics/*.md") if path.name != "README.md"]),
        "concepts": len(
            [path for path in vault_root.glob("wiki/concepts/*.md") if path.name != "README.md"]
        ),
        "derived": len(
            [path for path in vault_root.glob("wiki/derived/*.md") if path.name != "README.md"]
        ),
        "diary": len([path for path in vault_root.glob("wiki/diary/*.md") if path.name != "README.md"]),
        "decisions": len([p for p in vault_root.glob("wiki/decisions/*.md") if p.name != "README.md"]),
    }
    counts_actual = Counter(record.room for record in records)

    checks: list[tuple[str, bool, str]] = []
    for room, expected in counts_expected.items():
        actual = counts_actual.get(room, 0)
        checks.append(
            (f"{room} count matches vault", actual == expected, f"expected={expected}, actual={actual}")
        )

    unique_vault_paths = {record.vault_path for record in records}
    checks.append(
        (
            "Every export record maps to a unique vault path",
            len(unique_vault_paths) == len(records),
            f"unique={len(unique_vault_paths)}, records={len(records)}",
        )
    )
    unique_export_paths = {record.export_path for record in records}
    checks.append(
        (
            "Every export record maps to a unique export path",
            len(unique_export_paths) == len(records),
            f"unique={len(unique_export_paths)}, records={len(records)}",
        )
    )
    checks.append(
        (
            "Wake-up page is present",
            any(record.vault_path.endswith("second-brain-wake-up.md") for record in records),
            "wiki/derived/second-brain-wake-up.md",
        )
    )
    checks.append(
        (
            "Maintenance dashboard is present",
            any(
                record.vault_path.endswith("second-brain-maintenance-dashboard.md") for record in records
            ),
            "wiki/derived/second-brain-maintenance-dashboard.md",
        )
    )
    checks.append(
        (
            "Manifest exists",
            artifacts["manifest_path"].exists(),
            str(artifacts["manifest_path"]),
        )
    )
    checks.append(
        (
            "KG edges file exists",
            artifacts["edges_path"].exists(),
            str(artifacts["edges_path"]),
        )
    )
    checks.append(
        (
            "Status summary exists",
            artifacts["summary_path"].exists(),
            str(artifacts["summary_path"]),
        )
    )
    illegal_status_records = [
        record.vault_path for record in records if record.status not in (None, *ALLOWED_STATUS)
    ]
    checks.append(
        (
            "No illegal status values appear in exported records",
            not illegal_status_records,
            json.dumps(illegal_status_records, ensure_ascii=False),
        )
    )

    failed = False
    for label, passed, detail in checks:
        prefix = "PASS" if passed else "FAIL"
        print(f"[{prefix}] {label} ({detail})")
        if not passed:
            failed = True

    return 1 if failed else 0


def ensure_mempalace_module() -> None:
    try:
        __import__("mempalace")
    except ModuleNotFoundError as error:
        raise SystemExit(
            "MemPalace is not installed. Run `python -m pip install --user mempalace` and retry."
        ) from error


def run_mempalace_index(output_dir: Path, palace_dir: Path, wing: str, skip_init: bool) -> None:
    ensure_mempalace_module()
    if not skip_init:
        run_mempalace_command(["init", str(output_dir), "--yes"], palace_dir)
    run_mempalace_command(
        [
            "mine",
            str(output_dir),
            "--wing",
            wing,
            "--no-gitignore",
        ],
        palace_dir,
    )


def run_mempalace_command(arguments: list[str], palace_dir: Path | None = None) -> None:
    command = [sys.executable, "-m", "mempalace.cli"]
    if palace_dir is not None:
        command.extend(["--palace", str(palace_dir)])
    command.extend(arguments)
    print("Running:", " ".join(command))
    env = os.environ.copy()
    env.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    completed = subprocess.run(command, check=False, env=env)
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    vault_root = Path(args.vault_root).resolve()
    output_dir = Path(args.output_dir).resolve()
    palace_dir = Path(args.palace_dir).resolve()
    os.umask(0o077)
    if Path(args.output_dir).is_symlink():
        raise ValueError("不能通过符号链接切换输出目录")
    with staging(output_dir, vault_root, args.keep_output) as stage:
        before = fingerprint(vault_root)
        records = load_records(vault_root, args.wing)
        artifacts = export_records(records, stage, args.keep_output)
        summary = json.loads(artifacts["summary_path"].read_text())
        summary["fingerprint"] = before
        if (stage / catalog.DB_NAME).exists():
            (stage / catalog.DB_NAME).unlink()
        summary["catalog"] = catalog.build(stage, output_dir, records, build_edges(records), summary)
        artifacts["summary_path"].write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if before != fingerprint(vault_root):
            raise RuntimeError("建库期间原文有变动，保留原索引，请重试")
        if args.command == "smoke-test" and run_smoke_tests(records, artifacts, vault_root):
            # Leave the context via an exception: returning normally would publish a failed build.
            raise ValueError("结构检查未通过，保留上一次可用索引")
    artifacts = {key: output_dir / path.relative_to(stage) for key, path in artifacts.items()}
    print("SQLite", summary["catalog"])
    print_export_summary(records, artifacts)

    if args.command == "export":
        return 0
    if args.command == "smoke-test":
        return 0
    if args.command == "mine":
        run_mempalace_index(output_dir, palace_dir, args.wing, args.skip_init)
        print(f"Indexed export directory into MemPalace at {palace_dir}")
        print("Suggested next commands:")
        print(
            f'  python -m mempalace.cli --palace {palace_dir} search "Second Brain Wake-up" --wing {args.wing}'
        )
        print(f"  python -m mempalace.cli --palace {palace_dir} wake-up --wing {args.wing}")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
