"""Rebuildable SQLite index shared by CLI, local web reader and MCP."""

from __future__ import annotations

import collections
import datetime as dt
import json
import posixpath
import re
import sqlite3
import statistics
import unicodedata
from pathlib import Path

import semantic

SCHEMA = 3
DB_NAME = "brain.sqlite3"
HAN = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+")
DATES = re.compile(r"(?<!\d)(20\d\d-\d\d-\d\d)(?!\d)")
STOP = set(
    (
        "怎么 如何 是不 不是 是一 可以 真的 应该 哪些 什么 为什么 到底 有没有 之前 一个 "
        "我的 我想 这个 那个 现在 需要 我们 今天 多少 能否 哪个 哪里 还是 时候 最近 怎样 "
        "的是 了么 做到 能不 的更 还有 的话 因为 为什 么做 么判 么看 么用 么让 么办 么才"
    ).split()
)
LOW = {"AI", "ai", "agent", "agents", "一个", "问题", "工具", "产品", "项目", "模型"}
HIDDEN = {"navigation", "events"}
KNOWN_KINDS = {"项目", "自述", "讨论", "决定", "实验", "复核", "判断", "偏好", "观察", "修正", "计划"}
MARKDOWN_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\n]+)\)")
WIKILINK = re.compile(r"\[\[([^\]|\n]+)(?:\|([^\]\n]+))?\]\]")


def clean(value):
    text = MARKDOWN_LINK.sub(lambda m: m[1], value)
    text = WIKILINK.sub(lambda m: m[2] or m[1].split("/")[-1], text)
    text = re.sub(r"(?m)^\s*(?:> ?)?(?:#{1,6} +|\[![^\]]+\]|导航[：:].*|[-*] )", "", text)
    text = re.sub(r"(?m)^\s*\|(?:[ :|-]+)\|\s*$", "", text)
    text = re.sub(r"\s*\|\s*", " · ", text).strip(" ·")
    return re.sub(r"\s+", " ", text.replace("**", "").replace("\x60", "").replace(">", "")).strip()


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def tokens(text):
    for part in HAN.findall(normalize(text)):
        if part.isascii():
            if len(part) > 1 or part.isdigit():
                yield part
        elif len(part) == 1:
            yield part
        else:
            for i in range(len(part) - 1):
                yield part[i : i + 2]


def ivars(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def valid_date(value):
    text = str(value)
    if not DATES.fullmatch(text):
        raise ValueError("日期应为 YYYY-MM-DD")
    return dt.date.fromisoformat(text).isoformat()


def is_private_page(metadata):
    """The compiler's rules, for a page read straight from disk."""
    def listed(key):
        value = metadata.get(key)
        return [str(v).strip() for v in (value if isinstance(value, list) else [value]) if v]

    places = [
        posixpath.normpath(
            re.sub(r"^(?:\.{1,2}/)+", "", re.sub(r"^\[\[|\|.*$|\]\]$", "", v).replace("\\", "/"))
        )
        for key in ("sources", "raw_path", "raw") for v in listed(key)
    ]
    return (
        bool(metadata.get("private")) or metadata.get("visibility", "local") != "local"
        or metadata.get("source_type") == "audio"
        or bool({"diary", "daily-diary", "private"} & set(listed("tags")))
        # Citing a diary page is fine. Its text stays hidden there. A raw recording is the source itself.
        or any(v.startswith("raw/") and is_private_path(v) for v in places)
    )


def is_private_path(path):
    return path.startswith(
        (
            "wiki/diary/",
            "wiki/sources/daily-recording-",
            "wiki/sources/daily-diary-",
            "raw/audio/",
            "raw/markdown/daily-diary-",
        )
    ) or path in {"wiki/log.md", "wiki/sources/README.md"}


def public_body(text, links, restricted):
    """Hide links to private evidence even when Obsidian uses a short alias or relative path."""

    def mask(match):
        dest = links.get(match[0][2:-2])
        return "〔私人资料〕" if dest in restricted else match[0]

    text = WIKILINK.sub(mask, text)
    return re.sub(
        r"\[[^\]\n]*\]\((?:(?:\.\./)*|wiki/)(?:diary/|sources/daily-(?:recording|diary)-|raw/audio/|raw/markdown/daily-diary-)[^)\n]+\)",
        "〔私人资料〕",
        text,
    )


def catalog_role(record):
    if record.room in HIDDEN:
        return record.room
    if record.entity_type == "project":
        return "project"
    if record.note_name.startswith("daily-brief-") and DATES.search(record.note_name):
        return "daily"
    if record.room == "diary":
        return "diary"
    if record.room == "decisions":
        return "decision"
    if record.derived_type in {"review", "evidence", "question"}:
        return record.derived_type
    if record.room == "sources":
        return "source"
    return "knowledge"


def db_open(directory):
    path = (Path(directory) / DB_NAME).resolve()
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
        db.close()
        raise ValueError("索引版本已变化，请运行 ./brain build")
    return db


def metadata(db):
    return {r[0]: json.loads(r[1]) for r in db.execute("SELECT name,value FROM settings")}


def catalog_date(record, role):
    if role in ("daily", "diary"):
        match = DATES.search(record.note_name)
        if match:
            return valid_date(match[1])
    if role == "decision" and record.extra.get("milestones"):
        return max(item["day"] for item in record.extra["milestones"])
    return record.extra.get("date") or record.updated or record.created or ""


def retrieval_passages(path, body, cues):
    """Represent the author's questions and section openings independently of the page title."""
    for cue in cues:
        if len(cue) >= 7 and re.search(r"[\u3400-\u9fff]", cue):
            yield path, "cue", cue, cue
    body = re.sub(r"<!--[\s\S]*?-->", "", body)
    for section in re.split(r"(?m)^#{2,6} ", body):
        heading, _, content = section.partition("\n")
        if re.search(r"支撑|来源|证据|相关|资料|导航|Sources|材料|归档", heading):
            continue
        lines = []
        for paragraph in content.splitlines():
            line = clean(re.sub(r"^ *(?:[0-9]+\. +|[-*] +)", "", paragraph))
            if len(line) < 20 or not re.search(r"[\u3400-\u9fff]", line):
                continue
            if "http" in line or "〔私人资料〕" in line or "/wiki/" in line:
                continue
            lines.append(line)
            if sum(map(len, lines)) >= 140:
                break
        if lines:
            lead = clean(heading) + "。" + "".join(lines)[:140]
            yield path, "section", lead, lines[0][:165] + ("…" if len(lines[0]) > 165 else "")


def build(directory, previous, records, edges, summary):
    """Called on a staging directory. A failing build can never corrupt the last good index."""
    directory, previous = Path(directory), Path(previous)
    db = sqlite3.connect(directory / DB_NAME)
    db.executescript(f"""
        PRAGMA user_version = {SCHEMA};
        CREATE TABLE settings(name TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE pages(path TEXT PRIMARY KEY, title TEXT, room TEXT, note_type TEXT,
                          status TEXT, role TEXT, day TEXT, private INTEGER, description TEXT,
                          aliases TEXT, body TEXT, info TEXT);
        CREATE INDEX pages_day ON pages(role,day);
        CREATE TABLE history(day TEXT, known TEXT, kind TEXT, project TEXT, summary TEXT,
                             evidence TEXT, path TEXT, private INTEGER);
        CREATE INDEX history_known ON history(known,day);
        CREATE TABLE edges(source TEXT, relation TEXT, target TEXT);
        CREATE INDEX edges_source ON edges(source);
        CREATE INDEX edges_target ON edges(target);
        CREATE VIRTUAL TABLE lookup USING fts5(label, cues, text, tokenize='unicode61');
    """)
    pages = {r.vault_path: r for r in records}
    restricted = {r.vault_path for r in records if r.private}
    links = collections.defaultdict(set)
    for r in records:
        if r.private or catalog_role(r) in ("source", "daily", "diary", "events", "evidence"):
            continue
        for link in r.wikilinks:
            if link.alias and link.resolved_path and len(link.alias) <= 64:
                links[link.resolved_path].add(link.alias)
    db.executemany(
        "INSERT INTO edges VALUES(?,?,?)",
        [(edge["source"], edge["relation"], edge["target"]) for edge in edges],
    )
    texts = {}
    passages = []
    count = 0
    for r in records:
        path = r.vault_path
        role = catalog_role(r)
        day = catalog_date(r, role)
        aliases = list(dict.fromkeys(r.aliases + sorted(links[path])))
        hints = r.extra.get("questions", [])
        targets = {link.raw: link.resolved_path for link in r.wikilinks}
        targets.update(r.extra.get("attachments", {}))
        searchable = r.body if r.private else public_body(r.body, targets, restricted)
        raw = clean(searchable)
        desc = r.extra.get("summary") or raw[:210]
        info = {
            **r.extra,
            "created": r.created,
            "updated": r.updated,
            "sources": r.sources,
            "based_on": r.based_on,
            "raw_path": r.raw_path,
            "review_after": r.review_after,
            "superseded_by": r.superseded_by,
            "slug": r.note_name,
            "export_path": r.export_path,
            "links": targets,
        }
        entry = db.execute(
            "INSERT INTO pages VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                path,
                r.title,
                r.room,
                r.note_type,
                r.status,
                role,
                day,
                int(r.private),
                desc,
                ivars(aliases),
                r.body,
                ivars(info),
            ),
        )
        label = " ".join([r.title, r.note_name, *aliases])
        cues = " ".join([*hints, *r.extra.get("tags", []), desc[:120]])
        db.execute(
            "INSERT INTO lookup(rowid,label,cues,text) VALUES(?,?,?,?)",
            [entry.lastrowid, *(" ".join(tokens(s)) for s in (label, cues, raw))],
        )
        if not r.private and role not in HIDDEN | {"evidence"}:
            texts[path] = "。".join([r.title, *aliases[:6], *hints, desc])[:285]
            if role in {"project", "knowledge", "decision", "review"} and r.status != "superseded":
                passages.extend(retrieval_passages(path, searchable, hints + aliases))
        # One event per journal day, never a second event for the AI edition.
        if role == "diary" and DATES.fullmatch(r.note_name):
            other = f"wiki/diary/{day}-ai.md"
            known = max(day, valid_date(r.created or day))
            db.execute(
                "INSERT INTO history VALUES(?,?,?,?,?,?,?,1)",
                (
                    day,
                    known,
                    "日记",
                    "diary",
                    "当日有日记归档。打开原页查看当前版本。",
                    other if other in pages and (pages[other].created or day) <= known else path,
                    path,
                ),
            )
            count += 1
        for item in r.extra.get("milestones", []):
            if not isinstance(item, dict):
                raise ValueError("无效的时间线记录 " + path)
            event = valid_date(item["day"])
            known = valid_date(item["known"])
            evidence = item["evidence"]
            if (
                known < event
                or not item.get("summary")
                or item.get("kind") not in KNOWN_KINDS
                or not evidence
                or evidence.split("#")[0] not in pages
            ):
                raise ValueError("核对记录日期、类型或来源 " + path + " " + event)
            if isinstance(item.get("private"), str):
                raise ValueError("private 应使用 true 或 false " + path)
            private = int(r.private or bool(item.get("private")))
            if private and not r.private:
                raise ValueError("私人事件应写在单独的私人页 " + path)
            db.execute(
                "INSERT INTO history VALUES(?,?,?,?,?,?,?,?)",
                (
                    event,
                    known,
                    item["kind"],
                    r.extra.get("project", r.note_name),
                    item["summary"],
                    evidence,
                    path,
                    private,
                ),
            )
            count += 1
    native = semantic.index_vectors(db, previous / DB_NAME, texts, passages)
    data = {
        "built": summary["generated_at"],
        "native": native,
        "history_count": count,
        "record_count": len(records),
    }
    db.executemany("INSERT INTO settings VALUES(?,?)", [(k, ivars(v)) for k, v in data.items()])
    db.commit()
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise RuntimeError("SQLite 自检未通过")
    db.close()
    return data


def publication_window(query, role=None, *, today=None):
    """Resolve whole archive requests only. Leave questions and quoted text to search."""
    if role and role not in {"daily", "diary"}:
        return None
    today = today or dt.date.today()
    q = re.sub(r"\s+", "", normalize(query)).rstrip("?。")
    q = re.sub(r"^(?:帮我|给我|我想)?(?:看一下|看下|看看|打开|查找|找一下|找|看)", "", q)
    q = re.sub(r"^我的", "", q)
    name = r"(?:aihot)?(?:每日)?(?:日报|早报|晨报|日记)"
    label = re.search(name + r"$", q) or re.match(name, q)
    if label:
        category = "diary" if label.group().endswith("日记") else "daily"
        if role and role != category:
            return None
        q = (q[: label.start()] + q[label.end() :]).strip("的")
    elif role:
        category = role
    else:
        return None
    if not q and not label:
        return None
    start = end = today
    latest = q in {"最新", "最新一期", "最近一期", "最近一篇"}
    if q in {"", "最近", "近期"} or latest:
        start = dt.date.min
    elif q in {"今天", "今日", "昨天", "昨日", "前天"}:
        ago = {"今天": 0, "今日": 0, "昨天": 1, "昨日": 1, "前天": 2}[q]
        start = end = today - dt.timedelta(days=ago)
    elif q in {"本周", "这周", "上周", "上星期", "这星期"}:
        start = today - dt.timedelta(days=today.weekday())
        if q.startswith("上"):
            start, end = start - dt.timedelta(days=7), start - dt.timedelta(days=1)
    elif q in {"本月", "这个月", "上个月", "上月"}:
        start = today.replace(day=1)
        if q.startswith("上"):
            end = start - dt.timedelta(days=1)
            start = end.replace(day=1)
    elif q in {
        "近一周",
        "最近一周",
        "近7天",
        "最近7天",
        "近七天",
        "最近七天",
        "近30天",
        "最近30天",
        "近一个月",
        "最近一个月",
    }:
        start = today - dt.timedelta(days=29 if ("月" in q or "30" in q) else 6)
    elif match := re.fullmatch(r"(?:(20\d\d)[年./-])?(\d{1,2})[月./-](\d{1,2})[日号]?", q):
        year, month, day = match.groups()
        # An unqualified month/day means its most recent occurrence.
        y = int(year) if year else today.year - int((int(month), int(day)) > (today.month, today.day))
        try:
            start = end = dt.date(y, int(month), int(day))
        except ValueError:
            raise ValueError("请核对要找的归档日期。") from None
    else:
        return None
    return {"role": category, "since": start.isoformat(), "end": end.isoformat(), "latest": latest}


def constraints(query):
    """Keep explicit versions and quoted phrases intact when FTS splits punctuation."""
    q = normalize(query.strip())
    if len(q) > 2 and (q[0] + q[-1]) in {'""', "“”", "「」"}:
        phrase = q[1:-1].strip()
        if not phrase:
            raise ValueError("引号内请填写要精确查找的原话")
        return [re.compile(re.escape(phrase))], True
    versions = re.findall(
        r"(?<![a-z0-9])([a-z][a-z0-9_]*(?:-[a-z0-9_]+)*[ -]?v?\d+(?:\.\d+)+(?:-[a-z][a-z0-9_-]*)?)(?![a-z0-9])",
        q,
    )
    patterns = [re.compile(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9]|\.\d)") for v in versions]
    # Preserve opaque experiment ids and specific ISO dates.
    ids = re.findall(r"[a-z]{3,}[a-z0-9_-]*[0-9][a-z0-9_-]{2,}", q)
    patterns.extend(re.compile(re.escape(s)) for s in ids if not any(s in v for v in versions))
    if DATES.fullmatch(q):
        patterns.append(re.compile(re.escape(q)))
    return patterns, False


def sample(text, terms, fallback, width=165, *, literal=""):
    if literal:
        for para in text.split("\n\n"):
            if literal in normalize(para):
                line = clean(para)
                start = normalize(line).find(literal)
                if start >= 0:
                    first = max(0, start - 38)
                    return (
                        ("…" if first else "")
                        + line[first : first + width]
                        + ("…" if len(line) > first + width else "")
                    )
    lines = [
        clean(p)
        for p in text.split("\n\n")
        if p.strip() and not p.lstrip().startswith(("#", "|", "> [!info]"))
    ]

    def rank(line):
        s = normalize(line)
        return sum(1 if t in LOW else 3 for t in terms if t in s)

    best = max(lines, key=rank, default="")
    if not best or rank(fallback) >= rank(best):
        best = fallback
    first = min(
        (normalize(best).find(t) for t in terms if t in normalize(best) and t not in LOW), default=0
    )
    start = max(0, first - 35)
    return (
        ("…" if start else "") + best[start : start + width] + ("…" if len(best) > start + width else "")
    )


def ranked(
    db,
    query,
    *,
    private=False,
    room=None,
    note_type=None,
    status=None,
    role=None,
    limit=10,
    max_distance=1.5,
    vectors=True,
    window=None,
):
    query = query.strip()
    if not query or len(query) > 500:
        raise ValueError("请输入 1 至 500 个字符")
    limit = min(100, max(1, int(limit)))
    args = [int(private)]
    filters = ["p.private <= ?"]
    for col, value in [("room", room), ("note_type", note_type), ("status", status), ("role", role)]:
        if value:
            filters.append("p." + col + " = ?")
            args.append(value)
    if not room and not role and note_type not in {"log", "navigation"}:
        filters.append("p.role NOT IN ('navigation','events')")
    if not status:
        filters.append("coalesce(p.status,'') <> 'superseded'")
    condition = " AND ".join(filters)
    if window:
        # Missing dates stay empty. Never substitute a semantically similar issue.
        rows = db.execute(
            "SELECT p.* FROM pages p WHERE "
            + condition
            + " AND p.role = ? AND p.day BETWEEN ? AND ? ORDER BY p.day DESC,p.path LIMIT ?",
            args + [window["role"], window["since"], window["end"], limit],
        )
        hits = []
        for row in rows:
            if window["latest"] and hits and row["day"] != hits[0]["date"]:
                break
            hits.append(
                {
                    **card(row),
                    "export_path": json.loads(row["info"])["export_path"],
                    "type": row["note_type"],
                    "matched_via": ["archive-date"],
                    "keyword_score": 0,
                    "rank_score": 0,
                    "semantic_similarity": None,
                    "semantic_distance": None,
                    "coverage": 1,
                    "snippet": row["description"],
                    "partial": False,
                    "missing_terms": [],
                }
            )
        return hits, {**metadata(db)["native"], "available": False, "skipped": True}
    required, quoted = constraints(query)
    needle = normalize(query[1:-1].strip() if quoted else query)
    terms = list(dict.fromkeys(t for t in tokens(query) if t not in STOP and len(t) > 1))[:44]
    if not terms:
        terms = list(dict.fromkeys(tokens(query)))[:6]
    native = metadata(db)["native"]
    if not terms:
        return [], native
    single = len(needle) == 1 and "\u3400" <= needle <= "\u9fff"
    if single:
        # A single Chinese character inside a word has no bigram to match.
        # Narrow by SQL, then recheck the visible text after masking private links.
        rows = db.execute(
            "SELECT p.*, 1 AS weight FROM pages p WHERE "
            + condition
            + " AND (instr(p.title, ?) OR instr(p.aliases, ?) OR instr(p.body, ?))",
            args + [needle] * 3,
        ).fetchall()
    else:
        expr = " OR ".join('"' + t + '"' for t in terms)
        sql = (
            "SELECT p.*, -bm25(lookup,9,5,1) AS weight FROM lookup "
            "JOIN pages p ON lookup.rowid=p.rowid WHERE lookup MATCH ? AND "
            + condition
            + " ORDER BY weight DESC"
        )
        rows = db.execute(sql, [expr] + args).fetchall()
    natural = (
        len(query) >= 5
        and not required
        and not DATES.search(query)
        and bool(re.search(r"[\u3400-\u9fff]", query))
    )
    sim, passages, native = (
        semantic.similarity(db, query, native, include_passages=natural)
        if vectors and not quoted and not single and room not in {"diary", "events", "navigation"}
        else ({}, {}, native)
    )
    sim = {p: v for p, v in sim.items() if 1 - v <= max_distance and v > 0}
    nearest = sorted(sim, key=sim.get, reverse=True)
    # Distances are model-specific. An isolated nearest neighbour is informative;
    # the mere existence of one is not sufficient evidence of a match.
    median = statistics.median(sim.values()) if sim else 0
    spread = statistics.pstdev(sim.values()) if len(sim) > 5 else 1
    floor = max(0.46, median + spread * 1.7)
    top_semantic = {p: i + 1 for i, p in enumerate(nearest[:20]) if sim[p] >= floor}
    if query.isascii() and not rows:
        top_semantic = {}
    # One vote per page for each of two signals. An article with dozens of
    # headings cannot outrank other pages simply by repeating the same idea.
    votes = collections.defaultdict(dict)
    for kind, group in passages.items():
        for i, p in enumerate(sorted(group, key=group.get, reverse=True)[:5]):
            similarity, excerpt = group[p]
            if similarity >= 0.50 and 1 - similarity <= max_distance:
                bonus = 20 * min(1.0, (similarity - 0.435) / 0.14) / (1 + i * 0.4)
                votes[p][kind] = (bonus, excerpt)
    if (top_semantic or votes) and not query.isascii() and len(query) >= 4:
        seen = {row["path"] for row in rows}
        candidates = [p for p in nearest[:6] if p not in seen and sim[p] >= max(floor, 0.50)]
        candidates.extend(p for p in votes if p not in seen and p not in candidates)
        if candidates:
            rows.extend(
                db.execute(
                    "SELECT p.*, 0 AS weight FROM pages p WHERE p.path IN ("
                    + ",".join("?" * len(candidates))
                    + ") AND "
                    + condition,
                    candidates + args,
                )
            )
    exact = re.sub(r"\W", "", normalize(query))
    max_bm = max((float(r["weight"]) for r in rows), default=1.0) or 1.0
    matches = []
    restricted = (
        {r[0] for r in db.execute("SELECT path FROM pages WHERE private=1")} if not private else set()
    )
    phrase_boost = len(needle) >= 4 and len(terms) >= 2
    phrases = [part for part in HAN.findall(needle) if not part.isascii() and len(part) > 2]
    spans = {part[i : i + 3] for part in phrases for i in range(len(part) - 2)}
    for row in rows:
        item = json.loads(row["info"])
        path = row["path"]
        alias = json.loads(row["aliases"])
        labels = [row["title"], item["slug"], path, *alias]
        normalized = [re.sub(r"\W", "", normalize(s)) for s in labels]
        path_hit = exact in normalized
        title_hit = any(len(t) >= 3 and t in exact for t in normalized)
        shorter = any(len(exact) >= 2 and exact in t for t in normalized)
        visible = row["body"]
        if restricted and ("[[" in visible or "](" in visible):
            visible = public_body(visible, item["links"], restricted)
        body = normalize(visible)
        head = normalize(" ".join(labels + item.get("questions", [])))
        if single and needle not in head and needle not in body:
            continue
        if required and not all(test.search(head) or test.search(body) for test in required):
            continue
        head_tokens = {t for t in terms if t in head}
        matched = head_tokens | {t for t in terms if t in body}
        denom = sum(0.32 if t in LOW else 1 for t in terms)
        coverage = sum(0.32 if t in LOW else 1 for t in matched) / denom
        if (
            not path_hit
            and len(terms) >= 3
            and not matched.difference(LOW)
            and not title_hit
            and path not in top_semantic
            and path not in votes
        ):
            continue
        if (
            not path_hit
            and len(terms) >= 5
            and not title_hit
            and path not in top_semantic
            and path not in votes
        ):
            if (len(matched) < 2 and not head_tokens.difference(LOW)) or (
                coverage < 0.23 and not head_tokens and path not in top_semantic
            ):
                continue
        rank = float(row["weight"]) / max_bm * 42 + 24 * coverage + 27 * len(head_tokens) / len(terms)
        # Keep dense, contiguous phrases ahead of coincidental bigrams in long documents.
        rank += min(20, sum(6 if s in head else 2 if s in body else 0 for s in spans))
        methods = []
        if row["weight"] > 0:
            methods.append("substring" if single else "fts5")
        if path_hit:
            rank += 220 if exact in normalized[:3] else 142
            methods.append("exact")
        elif title_hit or shorter:
            rank += 39 if title_hit else 26
        if head_tokens:
            methods.append("title" if any(t in normalize(row["title"]) for t in head_tokens) else "alias")
        if needle in body:
            rank += 16
            if phrase_boost:
                rank += 57
                methods.append("phrase")
        elif phrase_boost and needle in head:
            rank += 45
        if row["role"] in {"knowledge", "project", "decision", "question"} and matched:
            rank *= 1.18
        if not role and not status and row["role"] == "evidence":
            rank *= 0.42
        if not role and not room and row["role"] == "daily" and not DATES.search(query):
            rank *= 0.81
        lexical = rank
        if path in top_semantic:
            methods.append("local-vector")
            # Rank fusion with a similarity floor. Exact titles remain the strongest signal.
            strength = max(0.0, min(1.0, (sim[path] - 0.46) / 0.12))
            rank += (28 + 48 * strength) / (1 + (top_semantic[path] - 1) * 0.29)
        if (
            votes
            and not (role or room or note_type or status)
            and row["role"] in {"daily", "source"}
            and coverage < 0.25
            and not path_hit
        ):
            rank *= 0.75
        for kind, (bonus, _) in votes.get(path, {}).items():
            methods.append(kind + "-vector")
            rank += bonus
        if not methods:
            continue
        matches.append(
            {
                "vault_path": path,
                "export_path": item["export_path"],
                "room": row["room"],
                "type": row["note_type"],
                "title": row["title"],
                "role": row["role"],
                "date": row["day"],
                "status": row["status"],
                "matched_via": methods,
                "keyword_score": round(lexical, 3),
                "rank_score": round(rank, 3),
                "semantic_similarity": round(sim[path], 5) if path in sim else None,
                "semantic_distance": round(1 - sim[path], 5) if path in sim else None,
                "coverage": round(coverage, 2),
                "private": bool(row["private"]),
                "snippet": row["description"],
                "_body": visible,
                "_passage": votes.get(path, {}).get("section"),
            }
        )
    matches.sort(key=lambda h: (h["rank_score"], h["date"] or "", h["vault_path"]), reverse=True)
    # A query for an unsupported measurement can retrieve related pages, never an invented answer.
    hits = matches[:limit]
    for hit in hits:
        body = hit.pop("_body")
        passage = hit.pop("_passage")
        literal = needle if len(needle) >= 2 or single else ""
        if required and not quoted:
            normalized = normalize(body)
            if literal not in normalized:
                literal = next((m[0] for pat in required if (m := pat.search(normalized))), "")
        if (
            passage
            and "exact" not in hit["matched_via"]
            and "phrase" not in hit["matched_via"]
            and hit["coverage"] < 0.32
        ):
            hit["snippet"] = passage[1]
        elif (
            single
            or quoted
            or required
            or "phrase" in hit["matched_via"]
            or hit["role"] not in {"project", "decision", "review"}
        ):
            hit["snippet"] = sample(body, terms, hit["snippet"], literal=literal)
        # Never infer missing quantities, recent events or completed actions from a related note.
        requested = set(
            re.findall(r"胜率|成交价|得分|昨晚|昨天|收入|发货|发布|上线|合同|奖金|实测", query)
        )
        hit["missing_terms"] = sorted(t for t in requested if t not in body and t not in hit["title"])
        hit["partial"] = bool(
            hit["missing_terms"] or (hit["coverage"] < 0.32 and "exact" not in hit["matched_via"])
        )
    return hits, native


def card(row):
    return {
        "vault_path": row["path"],
        "title": row["title"],
        "role": row["role"],
        "date": row["day"],
        "room": row["room"],
        "status": row["status"],
        "summary": row["description"],
        "private": bool(row["private"]),
    }


def timeline(db, *, as_of=None, since=None, project=None, kind=None, private=False, limit=80):
    """Only statements with evidence available at the cutoff. No present-day body or status."""
    end = valid_date(as_of or dt.date.today())
    start = valid_date(since or "2000-01-01")
    if end < start:
        raise ValueError("截止日期必须不早于起始日期")
    cond = "private<=? AND day BETWEEN ? AND ? AND known<=?"
    args = [int(private), start, end, end]
    if project:
        cond += " AND project=?"
        args.append(project)
    if kind:
        cond += " AND kind=?"
        args.append(kind)
    rows = db.execute(
        "SELECT day,known,kind,project,summary,evidence,path,private FROM history WHERE "
        + cond
        + " ORDER BY day DESC,known DESC,rowid DESC LIMIT ?",
        args + [min(500, max(1, int(limit)))],
    )
    return {
        "as_of": end,
        "since": start,
        "project": project,
        "events": [dict(r) for r in rows],
        "scope": "仅含已登记且证据在截止日前已知的事件。链接打开的是现有原页。",
    }


def listing(db, *, private=False, role=None, limit=None):
    cond = "private<=? AND role NOT IN ('events','navigation')"
    args = [int(private)]
    if role:
        cond += " AND role=?"
        args.append(role)
    return [
        card(r)
        for r in db.execute(
            "SELECT path,title,role,day,room,status,description,private FROM pages WHERE "
            + cond
            + " ORDER BY day DESC,path LIMIT ?",
            args + [-1 if limit is None else min(10000, max(1, int(limit)))],
        )
    ]


def read_page(db, path, *, private=False):
    row = db.execute("SELECT * FROM pages WHERE path=? AND private<=?", (path, int(private))).fetchone()
    if not row:
        raise ValueError("没有可读取的页面")
    item = json.loads(row["info"])
    sources = []
    refs = item["sources"] + (item["based_on"] if row["role"] != "project" else [])
    if item.get("raw_path"):
        refs.append(item["raw_path"])
    for ref in dict.fromkeys(refs):
        if (not private and is_private_path(ref)) or ref.startswith(("/", "file:", "..")):
            continue
        src = db.execute("SELECT * FROM pages WHERE path=?", (ref,)).fetchone()
        if src is None:
            if ref.startswith(("https://", "http://", "raw/", "docs/", "tools/", "inbox/")):
                sources.append({"title": ref, "reference": ref})
        elif private or not src["private"]:
            sources.append(card(src))
    consulted = {s["vault_path"] for s in sources if "vault_path" in s}
    linked = []
    for n in db.execute(
        """SELECT p.* FROM pages p JOIN
          (SELECT target AS path, 0 AS rev FROM edges WHERE source=?
             UNION SELECT source AS path, 1 FROM edges WHERE target=?) AS e ON p.path=e.path
          WHERE p.private<=? AND p.path<>? AND p.role IN ('knowledge','project','decision','review','question','evidence')
          GROUP BY p.path ORDER BY MIN(e.rev),p.day DESC,p.path LIMIT 12""",
        (path, path, int(private), path),
    ):
        if n["path"] not in consulted:
            linked.append(card(n))
    return {
        **card(row),
        "unverified": not item["sources"] and row["role"] == "daily",
        "body": row["body"],
        "links": item["links"],
        "aliases": json.loads(row["aliases"]),
        "next_step": item.get("next_step"),
        "project": item.get("project"),
        "questions": item.get("questions", []),
        "review_after": item.get("review_after"),
        "sources": sources,
        "related": linked,
        "raw_path": item.get("raw_path"),
        "url": item.get("url"),
        "superseded_by": item.get("superseded_by", []),
    }


# Fixed reading questions. Only an article's body can contribute to a trend count.
LENSES = [
    ("学习与复盘", "", r"阅读|学习|复盘|读书|练习", "哪件事值得实际试一次？"),
    ("产品与工具", "", r"原型|工具|产品|开发|软件|设计", "什么办法改善了使用体验？"),
    ("研究与验证", "", r"研究|实验|对照|验证|评测", "这个结论有独立验证吗？"),
]


def review(db, days=7, end=None, private=False):
    if int(days) not in (7, 30):
        raise ValueError("支持回看 7 或 30 天")
    count = int(days)
    stop = dt.date.fromisoformat(valid_date(end or dt.date.today()))
    start = stop - dt.timedelta(days=count - 1)
    earlier = start - dt.timedelta(days=count)
    rows = db.execute(
        """SELECT path,title,day,body,info FROM pages WHERE role='daily' AND private<=?
                          AND day BETWEEN ? AND ? ORDER BY day DESC""",
        (int(private), earlier.isoformat(), stop.isoformat()),
    ).fetchall()
    current = [r for r in rows if r["day"] >= start.isoformat()]
    unverified = {r["day"] for r in rows if not json.loads(r["info"])["sources"]}
    missing_evidence = sorted(day for day in unverified if day >= start.isoformat())
    previous_missing = len(unverified) - len(missing_evidence)

    def entry(row):
        return {
            "date": row["day"],
            "title": row["title"],
            "vault_path": row["path"],
            "unverified": row["day"] in unverified,
        }

    hidden = set() if private else {r[0] for r in db.execute("SELECT path FROM pages WHERE private=1")}
    paragraphs = {}
    for row in rows:
        if row["day"] in unverified:
            continue
        body = row["body"]
        if hidden:
            body = public_body(body, json.loads(row["info"])["links"], hidden)
        body = re.split(r"(?m)^##\s+\**(?:知识库|本次知识库|入库|来源清单|知识沉淀)", body)[0]
        paragraphs[row["path"]] = [
            clean(p) for p in body.split("\n\n") if not p.startswith(("# ", "## ", "> [!info]"))
        ]
    lenses = []
    for title, path, pattern, question in LENSES:
        rx = re.compile(pattern, re.I)
        signals = []
        prior = 0
        for row in rows:
            if row["day"] in unverified:
                continue
            match = next((p for p in paragraphs[row["path"]] if rx.search(p)), None)
            if not match:
                continue
            if row["day"] < start.isoformat():
                prior += 1
            else:
                at = max(0, rx.search(match).start() - 48)
                signals.append(
                    {
                        **entry(row),
                        "excerpt": ("…" if at else "")
                        + match[at : at + 170]
                        + ("…" if len(match) > at + 170 else ""),
                    }
                )
        if signals:
            lenses.append(
                {
                    "title": title,
                    "topic": path,
                    "question": question,
                    "count": len(signals),
                    "previous": prior,
                    "evidence": signals,
                }
            )
    dates = {r["day"] for r in current}
    return {
        "since": start.isoformat(),
        "end": stop.isoformat(),
        "days": count,
        "issues": len(current),
        "previous_issues": len(rows) - len(current),
        "previous_since": earlier.isoformat(),
        "unverified": missing_evidence,
        "eligible": len(current) - len(missing_evidence),
        "previous_eligible": len(rows) - len(current) - previous_missing,
        "missing": [
            (start + dt.timedelta(days=i)).isoformat()
            for i in range(count)
            if (start + dt.timedelta(days=i)).isoformat() not in dates
        ],
        "briefs": [entry(r) for r in current],
        "themes": sorted(lenses, key=lambda l: -l["count"]),
        "scope": "按已登记来源的日报正文关键词分组，同一主题每期最多计一次。摘录仅供复核，未归档日不推断新闻数量。",
    }
