#!/usr/bin/env python3
"""
Hermes Wiki Tool — Upgraded implementation of nashsu/llm_wiki patterns.

Key improvements over simple version:
- Fence-aware FILE block parser (handles CRLF, fence-embedded markers, etc.)
- sources-merge: multi-source pages don't clobber each other's sources field
- slug_map fixes: stores BOTH full-path AND short slugs for correct orphan detection
- update-index: full-rebuild approach (not per-entry insertion)
- Robust cache validation: checks files still exist on disk

Usage:
  python wiki_tool.py <command> [options]

Commands:
  init           Create wiki structure
  cache-check    SHA256 check — returns JSON
  write-blocks   Parse ---FILE:--- blocks and write wiki pages
  update-index   Rebuild wiki/index.md from disk
  append-log     Append entry to wiki/log.md
  lint           Structural health checks
  clean          Remove orphan files
  search         Full-text search (BM25 + optional semantic rerank)
  search-config  Configure embedding backend for semantic search
  graph          Build knowledge graph JSON
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Optional


# ── File utilities ─────────────────────────────────────────────────────────────

def ensure_dir(path: Path):
    path.mkdir(parents=True, exist_ok=True)


def read_file(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_file(path: Path, content: str):
    ensure_dir(path.parent)
    path.write_text(content, encoding="utf-8")


def sha256_content(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def file_exists(path: Path) -> bool:
    return path.exists()


# ── Cache ──────────────────────────────────────────────────────────────────────

CACHE_FILE = ".wiki-cache.json"


def load_cache(wiki_root: Path) -> dict:
    cache_path = wiki_root / CACHE_FILE
    if cache_path.exists():
        try:
            return json.loads(cache_path.read_text())
        except Exception:
            pass
    return {"ingest": {}, "enrich": {}}


def save_cache(wiki_root: Path, cache: dict):
    (wiki_root / CACHE_FILE).write_text(json.dumps(cache, indent=2))


# ── Init ────────────────────────────────────────────────────────────────────────

DEFAULT_SCHEMA = """# Wiki Schema

## Domain
[Define your wiki domain — e.g., AI/ML research, startup intelligence, personal knowledge]

## Page Types
| Type | Directory | Purpose |
|------|-----------|---------|
| person | wiki/people/ | People (biographies, authors, entrepreneurs, researchers) |
| book | wiki/books/ | Books and publications |
| entity | wiki/entities/ | Organizations, tools, products, datasets, technologies |
| concept | wiki/concepts/ | Ideas, techniques, phenomena, frameworks |
| source | wiki/sources/ | Papers, articles, talks |
| query | wiki/queries/ | Open questions under active investigation |
| comparison | wiki/comparisons/ | Side-by-side analyses |
| synthesis | wiki/synthesis/ | Cross-cutting conclusions |

## Naming
- Files: `kebab-case.md`
- People: `first-last.md` (e.g., `zhang-lei.md`)
- Books: `book-title-slug.md` (e.g., `value-zhao-lei.md`)
- Concepts: descriptive noun phrases (e.g., `chain-of-thought.md`)
- Sources: `author-year-slug.md` or `source-basename.md`

## Frontmatter
All pages must include YAML frontmatter:

```yaml
---
type: person | book | entity | concept | source | query | comparison | synthesis
title: Human-readable title
tags: []
related: []
created: YYYY-MM-DD
updated: YYYY-MM-DD
sources: ["original-filename"]
---
```

## Wikilinks
- Use [[page-slug]] syntax to link between wiki pages
- Every entity/concept should appear in wiki/index.md
- Minimum 2 outbound links per content page

## Ingest Output Format
When generating wiki pages, use this block format:

```
---FILE: wiki/<type>/<slug>.md
---
[frontmatter]
---

[content]
---END FILE---
```

## Tag Taxonomy
[Define 10-20 top-level tags before using them. Example:]
- model, architecture, benchmark, training
- person, company, lab, open-source
- optimization, fine-tuning, inference, alignment
- comparison, timeline, controversy

## Update Policy
When sources contradict:
1. Note the contradiction in the relevant page
2. Create or update a query page to track the open question
3. Link both sources from the query page
"""


def cmd_init(wiki_root: Path, domain: str = ""):
    """Initialize a new wiki project."""
    if wiki_root.exists() and any(wiki_root.iterdir()):
        print(f"Warning: {wiki_root} is not empty. Aborting.", file=sys.stderr)
        sys.exit(1)

    dirs = [
        wiki_root / "wiki" / "people",
        wiki_root / "wiki" / "books",
        wiki_root / "wiki" / "entities",
        wiki_root / "wiki" / "concepts",
        wiki_root / "wiki" / "sources",
        wiki_root / "wiki" / "queries",
        wiki_root / "wiki" / "comparisons",
        wiki_root / "wiki" / "synthesis",
        wiki_root / "raw" / "articles",
        wiki_root / "raw" / "papers",
        wiki_root / "raw" / "transcripts",
        wiki_root / "raw" / "assets",
    ]
    for d in dirs:
        ensure_dir(d)

    schema = DEFAULT_SCHEMA
    if domain:
        schema = re.sub(
            r"\[Define your wiki domain.*?\]",
            domain,
            schema,
            flags=re.DOTALL
        )
    write_file(wiki_root / "schema.md", schema)

    purpose = f"# Wiki Purpose\n\nDomain: {domain or 'General knowledge'}\n\n[Why does this wiki exist? What questions is it trying to answer?]"
    write_file(wiki_root / "purpose.md", purpose)

    today = date.today().isoformat()
    index = f"""# Wiki Index

> Content catalog. Last updated: {today}

## People

## Books

## Entities

## Concepts

## Sources

## Queries

## Comparisons

## Synthesis
"""
    write_file(wiki_root / "wiki" / "index.md", index)

    log = f"# Wiki Log\n\n> Chronological record. Format: `## [YYYY-MM-DD] action | subject`\n\n## [{today}] create | Wiki initialized\n- Domain: {domain or 'general'}\n"
    write_file(wiki_root / "wiki" / "log.md", log)

    save_cache(wiki_root, {"ingest": {}, "enrich": {}})

    print(f"Wiki initialized at {wiki_root}")


# ── Cache Check ─────────────────────────────────────────────────────────────────

def cmd_cache_check(source_path: Path, wiki_root: Path) -> dict:
    """
    Check if source needs re-ingesting.
    Returns dict: {"status": "hit", "files": [...]} or {"status": "miss", "hash": ..., "file_name": ...}
    """
    if not source_path.exists():
        print(f"Source not found: {source_path}", file=sys.stderr)
        sys.exit(1)

    content = read_file(source_path)
    file_name = source_path.name
    cache = load_cache(wiki_root)

    content_hash = sha256_content(content)
    cached = cache.get("ingest", {}).get(file_name, {})

    if cached.get("hash") == content_hash:
        cached_paths = cached.get("files", [])
        if cached_paths:
            # Verify ALL written files still exist on disk
            all_exist = all((wiki_root / p).exists() for p in cached_paths)
            if all_exist:
                print(f"[cache hit] Source unchanged. {len(cached_paths)} files from previous ingest.")
                return {"status": "hit", "files": cached_paths}

    print(f"[cache miss] Source needs re-ingesting.")
    return {"status": "miss", "hash": content_hash, "file_name": file_name}


# ── FILE Block Parser (fence-aware) ────────────────────────────────────────────

OPENER_RE = re.compile(r"^---\s*FILE:\s*(.+?)\s*---\s*$", re.IGNORECASE)
CLOSER_RE = re.compile(r"^---\s*END\s+FILE\s*---\s*$", re.IGNORECASE)
FENCE_RE  = re.compile(r"^\s{0,3}(`+|~+)")


def parse_file_blocks(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """
    Robust parser for ---FILE: path --- content ---END FILE--- blocks.

    Handles:
    - CRLF normalization (H1)
    - Case/space variants in opener/closer (H3)
    - Fence-embedded ---END FILE--- markers (H5)
    - Unclosed blocks → warnings (H2)
    - Empty paths → warnings (H6)

    Returns: (blocks, warnings)
      blocks: list of (slug_path, content) tuples
      warnings: list of human-readable warning messages
    """
    warnings = []
    blocks = []

    # H1 fix: normalize CRLF → LF
    normalized = text.replace("\r\n", "\n")
    lines = normalized.split("\n")

    i = 0
    while i < len(lines):
        opener_match = OPENER_RE.match(lines[i])
        if not opener_match:
            i += 1
            continue

        path = opener_match.group(1).strip()
        i += 1  # consume opener

        content_lines = []
        fence_char = None      # tracks if we're inside ``` or ~~~
        fence_len = 0
        closed = False

        while i < len(lines):
            line = lines[i]

            # Update fence state BEFORE checking closer (H5 fix)
            fence_match = FENCE_RE.match(line)
            if fence_match:
                run = fence_match.group(1)
                char = run[0]  # '`' or '~'
                length = len(run)
                if fence_char is None:
                    fence_char = char
                    fence_len = length
                elif char == fence_char and length >= fence_len:
                    fence_char = None
                    fence_len = 0
                content_lines.append(line)
                i += 1
                continue

            # Closer only valid outside fences
            if fence_char is None and CLOSER_RE.match(line):
                closed = True
                i += 1
                break

            content_lines.append(line)
            i += 1

        if not closed:
            label = path or "(unnamed)"
            msg = f'FILE block "{label}" was not closed before end of stream — likely truncation. Block dropped.'
            print(f"[WARN] {msg}", file=sys.stderr)
            warnings.append(msg)
            continue

        if not path:
            msg = "FILE block with empty path skipped (LLM omitted the path after `---FILE:`)."
            print(f"[WARN] {msg}", file=sys.stderr)
            warnings.append(msg)
            continue

        blocks.append((path, "\n".join(content_lines)))

    return blocks, warnings


# ── Sources Merge ───────────────────────────────────────────────────────────────

def parse_sources(content: str) -> list[str]:
    """
    Extract `sources: [...]` from YAML frontmatter.
    Handles both inline form: sources: ["a.md", "b.md"]
    And multi-line form: sources:\n  - "a.md"\n  - "b.md"
    """
    fm_match = re.match(r"^---\n(.*?)\n---", content, re.DOTALL)
    if not fm_match:
        return []

    fm = fm_match.group(1)

    # Multi-line YAML list form
    multi = re.search(r"^sources:\s*\n((?:\s+-\s+.+\n?)+)", fm, re.MULTILINE)
    if multi:
        out = []
        for line in multi.group(1).split("\n"):
            m = re.match(r"^\s+-\s+['\"]?(.+?)['\"]?\s*$", line)
            if m and m.group(1):
                out.append(m.group(1).strip())
        return out

    # Inline form: sources: ["a.md", "b.md"]
    inline = re.search(r"^sources:\s*\[([^\]]*)\]", fm, re.MULTILINE)
    if not inline:
        return []
    body = inline.group(1).strip()
    if not body:
        return []
    return [s.strip().strip("'\"").strip() for s in body.split(",") if s.strip()]


def merge_sources_lists(existing: list[str], incoming: list[str]) -> list[str]:
    """Union of two source lists, case-insensitively deduped. Preserves existing order."""
    seen = set()
    out = []
    for s in [*existing, *incoming]:
        key = s.lower()
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def merge_sources_content(new_content: str, existing_content: str | None) -> str:
    """
    Merge sources field when LLM re-generates a page that already exists.
    - new_content: what LLM just emitted
    - existing_content: what's currently on disk (or None)
    Returns: merged content with unified sources field.
    """
    if not existing_content:
        return new_content

    old_sources = parse_sources(existing_content)
    if not old_sources:
        return new_content

    new_sources = parse_sources(new_content)
    merged = merge_sources_lists(old_sources, new_sources)

    # Check if merge is a no-op
    if len(merged) == len(new_sources) and all(s.lower() == ns.lower() for s, ns in zip(merged, new_sources)):
        return new_content

    # Rewrite the sources field in new_content's frontmatter
    return rewrite_frontmatter_sources(new_content, merged)


def rewrite_frontmatter_sources(content: str, sources: list[str]) -> str:
    """Replace (or insert) the sources field in frontmatter with the given list."""
    serialized = ", ".join(f'"{s}"' for s in sources)
    new_line = f"sources: [{serialized}]"

    # Check if frontmatter exists at all
    fm_match = re.match(r"^(---\n)(.*?)(\n---)", content, re.DOTALL)
    if not fm_match:
        return content  # No frontmatter to modify

    open_d, fm_body, close_d = fm_match.group(1), fm_match.group(2), fm_match.group(3)

    # Replace existing inline sources:
    if re.search(r"^sources:\s*\[[^\]]*\]", fm_body, re.MULTILINE):
        rewritten = re.sub(r"^sources:\s*\[[^\]]*\]", new_line, fm_body, flags=re.MULTILINE)
        return open_d + rewritten + close_d + content[fm_match.end():]

    # Replace existing multi-line sources:
    if re.search(r"^sources:\s*\n\s+-", fm_body, re.MULTILINE):
        rewritten = re.sub(r"^sources:\s*\n(?:\s+-\s+.+\n?)+", new_line, fm_body, flags=re.MULTILINE)
        return open_d + rewritten + close_d + content[fm_match.end():]

    # No sources field — append one
    rewritten = fm_body + "\n" + new_line
    return open_d + rewritten + close_d + content[fm_match.end():]


# ── Write FILE Blocks ──────────────────────────────────────────────────────────

def cmd_write_blocks(wiki_root: Path, blocks_text: str = "",
                     update_cache: bool = False,
                     source_file: str = "", source_hash: str = "") -> tuple[list[str], list[str]]:
    """
    Parse ---FILE:--- blocks from LLM output and write to wiki.
    Returns: (written_paths, warnings)
    """
    if not wiki_root.exists():
        print(f"Wiki not found at {wiki_root}. Run init first.", file=sys.stderr)
        sys.exit(1)

    if not blocks_text:
        blocks_text = sys.stdin.read()

    file_blocks, parse_warnings = parse_file_blocks(blocks_text)

    if not file_blocks:
        print("[WARN] No FILE blocks found in input.", file=sys.stderr)
        return [], parse_warnings

    written = []
    all_warnings = list(parse_warnings)

    for slug_path, content in file_blocks:
        if not str(slug_path).startswith("wiki/"):
            msg = f'SKIP "{slug_path}" — must be under wiki/'
            print(f"  [WARN] {msg}", file=sys.stderr)
            all_warnings.append(msg)
            continue

        target = wiki_root / slug_path

        # Sources merge for existing files
        try:
            if target.exists():
                existing = read_file(target)
                final_content = merge_sources_content(content, existing)
            else:
                final_content = content
            write_file(target, final_content)
            written.append(slug_path)
            print(f"Written: {slug_path}")
        except Exception as e:
            msg = f'Failed to write "{slug_path}": {e}'
            print(f"  [ERROR] {msg}", file=sys.stderr)
            all_warnings.append(msg)

    print(f"\n{len(written)} files written.")

    # Update cache
    if update_cache and source_file and source_hash and written:
        cache = load_cache(wiki_root)
        cache.setdefault("ingest", {})[source_file] = {
            "hash": source_hash,
            "files": written,
            "timestamp": time.time(),
        }
        save_cache(wiki_root, cache)
        print(f"Cache updated for {source_file}.")

    return written, all_warnings


# ── Update Index ───────────────────────────────────────────────────────────────

DIR_TO_SECTION = {
    "people":       "## People",
    "books":        "## Books",
    "entities":     "## Entities",
    "concepts":     "## Concepts",
    "sources":      "## Sources",
    "queries":      "## Queries",
    "comparisons":  "## Comparisons",
    "synthesis":    "## Synthesis",
}
SECTION_ORDER = ["people", "books", "entities", "concepts", "sources", "queries", "comparisons", "synthesis"]


def _extract_title(path: Path) -> Optional[str]:
    """Extract title from frontmatter or first H1."""
    try:
        content = read_file(path)
        m = re.search(r"^title:\s+['\"]?(.+?)['\"]?\s*$", content, re.MULTILINE)
        if m:
            return m.group(1).strip()
        m = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
        if m:
            return m.group(1).strip()
        return None
    except Exception:
        return None


def cmd_update_index(wiki_root: Path, _paths: list[str] = None):
    """Rebuild wiki/index.md from all existing wiki pages (full rebuild, not append)."""
    index_path = wiki_root / "wiki" / "index.md"
    wiki_dir = wiki_root / "wiki"

    all_pages: dict[str, list[tuple]] = {t: [] for t in SECTION_ORDER}

    for subdir in SECTION_ORDER:
        d = wiki_dir / subdir
        if not d.exists():
            continue
        for f in sorted(d.glob("*.md")):
            title = _extract_title(f) or f.stem
            slug = f.stem
            all_pages[subdir].append((slug, title))

    # Sort each section alphabetically by title
    for t in SECTION_ORDER:
        all_pages[t].sort(key=lambda x: x[1])

    lines = ["# Wiki Index", "",
             f"> Content catalog. Last updated: {date.today().isoformat()}", ""]
    for section_type in SECTION_ORDER:
        pages = all_pages[section_type]
        heading = DIR_TO_SECTION.get(section_type, f"## {section_type.title()}")
        lines.append(heading)
        if pages:
            for slug, title in pages:
                lines.append(f"- [[{slug}]] — {title}")
        lines.append("")

    write_file(index_path, "\n".join(lines))
    total = sum(len(v) for v in all_pages.values())
    sections_with_content = len([v for v in all_pages.values() if v])
    print(f"Index rebuilt: {total} pages across {sections_with_content} sections.")


# ── Append Log ─────────────────────────────────────────────────────────────────

def cmd_append_log(wiki_root: Path, action: str, details: list[str]):
    """Append an entry to wiki/log.md."""
    log_path = wiki_root / "wiki" / "log.md"
    today = date.today().isoformat()
    entry = f"\n## [{today}] {action}\n"
    if details:
        entry += "\n".join(f"- {d}" for d in details) + "\n"

    try:
        existing = read_file(log_path)
    except FileNotFoundError:
        existing = "# Wiki Log\n\n> Chronological record.\n\n"

    write_file(log_path, existing + entry)
    print(f"Log entry added: {action}")


# ── Lint ───────────────────────────────────────────────────────────────────────

WIKILINK_RE = re.compile(r"\[\[([^\]|]+?)(?:\|[^\]]+?)?\]\]")


def cmd_lint(wiki_root: Path) -> int:
    """Run structural lint checks. Returns number of issues found."""
    issues = 0
    print(f"Linting wiki at {wiki_root}")
    wiki_dir = wiki_root / "wiki"

    wiki_files = [
        f for f in wiki_dir.rglob("*.md")
        if f.name not in ("index.md", "log.md", "overview.md")
    ]

    # slug_map: BOTH full-path AND short-slug (Bug fix #1)
    slug_map: dict[str, Path] = {}
    for f in wiki_files:
        rel = f.relative_to(wiki_dir).as_posix()
        slug = rel.replace(".md", "")
        slug_map[slug.lower()] = f
        slug_map[f.stem.lower()] = f  # short slug for orphan check

    # Collect outbound links per file
    outbound_map: dict[str, list[str]] = {}
    inbound: set[str] = set()

    for f in wiki_files:
        content = read_file(f)
        rel = f.relative_to(wiki_dir).as_posix().replace(".md", "").lower()
        outlinks = []
        for m in WIKILINK_RE.finditer(content):
            target = m.group(1).strip().lower()
            outlinks.append(target)
            inbound.add(target)
            inbound.add(rel)  # full slug too
        outbound_map[rel] = outlinks

    # 1. Orphan pages
    print("\n=== Orphan Pages (no inbound links) ===")
    has_orphan = False
    for f in wiki_files:
        rel = f.relative_to(wiki_dir).as_posix().replace(".md", "").lower()
        if rel not in inbound:
            print(f"  [orphan] {f.relative_to(wiki_root)}")
            issues += 1
            has_orphan = True
    if not has_orphan:
        print("  (none)")

    # 2. Broken wikilinks
    print("\n=== Broken Wikilinks ===")
    has_broken = False
    for f in wiki_files:
        content = read_file(f)
        for m in WIKILINK_RE.finditer(content):
            target = m.group(1).strip().lower()
            if target not in slug_map:
                print(f"  [broken] {f.name} -> [[{m.group(1)}]]")
                issues += 1
                has_broken = True
    if not has_broken:
        print("  (none)")

    # 3. Pages without outbound links
    print("\n=== Pages without outbound links ===")
    has_no_out = False
    for f in wiki_files:
        rel = f.relative_to(wiki_dir).as_posix().replace(".md", "").lower()
        if rel not in outbound_map or len(outbound_map[rel]) == 0:
            print(f"  [no-outlinks] {f.relative_to(wiki_root)}")
            issues += 1
            has_no_out = True
    if not has_no_out:
        print("  (none)")

    print(f"\nTotal issues: {issues}")
    return issues


# ── Clean ───────────────────────────────────────────────────────────────────────

def cmd_clean(wiki_root: Path):
    """Remove orphan files detected by lint."""
    wiki_dir = wiki_root / "wiki"
    wiki_files = [
        f for f in wiki_dir.rglob("*.md")
        if f.name not in ("index.md", "log.md", "overview.md")
    ]

    slug_map: dict[str, Path] = {}
    for f in wiki_files:
        rel = f.relative_to(wiki_dir).as_posix().replace(".md", "")
        slug_map[rel.lower()] = f
        slug_map[f.stem.lower()] = f

    inbound: set[str] = set()
    for f in wiki_files:
        content = read_file(f)
        for m in WIKILINK_RE.finditer(content):
            target = m.group(1).strip().lower()
            inbound.add(target)

    removed = 0
    for f in wiki_files:
        rel = f.relative_to(wiki_dir).as_posix().replace(".md", "").lower()
        if rel not in inbound:
            print(f"  [remove] {f.relative_to(wiki_root)}")
            f.unlink()
            removed += 1

    print(f"\nRemoved {removed} orphan file(s).")
    if removed > 0:
        cmd_update_index(wiki_root)


# ── Search ───────────────────────────────────────────────────────────────────────

# Scoring constants (matched to nashsu/llm_wiki search.ts)
_FILENAME_EXACT_BONUS   = 200
_PHRASE_IN_TITLE_BONUS  = 50
_CONTENT_PER_OCC        = 20
_MAX_OCC_COUNTED        = 10
_TITLE_TOKEN_WEIGHT     = 5
_CONTENT_TOKEN_WEIGHT   = 1
_MAX_RESULTS            = 20
_SNIPPET_CONTEXT        = 80

_STOP_WORDS = {
    # Chinese
    "的", "是", "了", "什么", "在", "有", "和", "与", "对", "从",
    "为", "这", "那", "你", "我", "他", "她", "它", "们",
    "来", "去", "到", "把", "被", "让", "给", "用", "做", "成",
    "就", "也", "都", "要", "会", "能", "可", "以", "而", "但",
    "如果", "因为", "所以", "虽然", "但是", "而且", "或者", "并且",
    "一个", "一些", "这个", "那个", "自己", "现在", "以前", "以后",
    # English
    "the", "is", "a", "an", "what", "how", "are", "was", "were",
    "do", "does", "did", "be", "been", "being", "have", "has", "had",
    "it", "its", "in", "on", "at", "to", "for", "of", "with", "by",
    "this", "that", "these", "those", "and", "or", "but", "if", "then",
}


def _tokenize_query(query: str) -> list[str]:
    """
    CJK bigram + char unigrams + English word tokenisation.
    "深度学习" -> ["深度", "度学", "习", "深", "度", "学", "习"]
    """
    tokens = []
    chinese_seqs = re.findall(r'[\u4e00-\u9fff]+', query)
    english_seqs = re.findall(r'[a-zA-Z0-9_]+', query)

    for seq in chinese_seqs:
        if len(seq) == 1:
            tokens.append(seq)
        else:
            for i in range(len(seq) - 1):
                tokens.append(seq[i:i+2])
            tokens.append(seq)
            for ch in seq:
                tokens.append(ch)

    for seq in english_seqs:
        lower = seq.lower()
        if lower not in _STOP_WORDS and len(lower) > 1:
            tokens.append(lower)

    return tokens


def _extract_title(content: str, filename: str) -> str:
    """frontmatter title > H1 > filename stem"""
    fm = re.match(r'^---\n(.*?)\n---', content, re.DOTALL)
    if fm:
        m = re.search(r'^title:\s*(.+)$', fm.group(1), re.MULTILINE)
        if m:
            return m.group(1).strip().strip('"\'')
    h1 = re.search(r'^#\s+(.+)$', content, re.MULTILINE)
    if h1:
        return h1.group(1).strip()
    return Path(filename).stem


def _build_snippet(content: str, query: str) -> str:
    """Extract ~80 chars of context around first query match."""
    lines = content.split('\n')
    flat = ' '.join(l.strip() for l in lines if l.strip())
    q_lower = query.lower()
    pos = flat.lower().find(q_lower)
    if pos == -1:
        return (flat[:_SNIPPET_CONTEXT * 2] +
                ("..." if len(flat) > _SNIPPET_CONTEXT * 2 else ""))
    start = max(0, pos - _SNIPPET_CONTEXT)
    end   = min(len(flat), pos + len(query) + _SNIPPET_CONTEXT)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(flat) else ""
    return prefix + flat[start:end] + suffix


def _flatten_md_files(root: Path) -> list[tuple[Path, str, str]]:
    """Recursively collect all .md files: (Path, title, raw_content)."""
    results = []
    for md in root.rglob("*.md"):
        if md.name.startswith('.'):
            continue
        try:
            text = md.read_text(encoding="utf-8")
        except Exception:
            continue
        title = _extract_title(text, md.name)
        results.append((md, title, text))
    return results


def _search_files(
    files: list[tuple[Path, str, str]],
    tokens: list[str],
    query: str,
) -> list[dict]:
    """
    BM25-inspired scoring over wiki text.
    Score = filename_exact_bonus + phrase_in_title_bonus + content_occ_bonus
            + sum(token_weights)
    """
    query_lower = query.lower()
    results = []

    for path, title, content in files:
        stem_lower = Path(path).stem.lower()
        score = 0
        title_lower = title.lower()
        content_lower = content.lower()

        # 1. Exact filename match
        if query_lower == stem_lower:
            score += _FILENAME_EXACT_BONUS

        # 2. Phrase in title
        if query_lower in title_lower:
            score += _PHRASE_IN_TITLE_BONUS

        # 3. Phrase occurrences in body (capped)
        occ = content_lower.count(query_lower)
        score += min(occ, _MAX_OCC_COUNTED) * _CONTENT_PER_OCC

        # 4. Token matches
        for tok in tokens:
            tok_lower = tok.lower()
            if tok_lower in title_lower:
                score += _TITLE_TOKEN_WEIGHT
            count = content_lower.count(tok_lower)
            score += min(count, _MAX_OCC_COUNTED) * _CONTENT_TOKEN_WEIGHT

        if score > 0:
            results.append({
                "path":   str(path),
                "title":  title,
                "snippet": _build_snippet(content, query),
                "titleMatch": query_lower in title_lower,
                "score":  score,
            })

    return sorted(results, key=lambda r: r["score"], reverse=True)[:_MAX_RESULTS]


# ── Embedding (optional vector search) ─────────────────────────────────────────

class Embedder:
    """
    Pluggable embedding backend. Configure via embedder.configure(endpoint, api_key, model).
    Falls back gracefully when not configured.
    """
    def __init__(self):
        self.endpoint: str = ""
        self.api_key: str = ""
        self.model: str = "embo-01"
        self._cache: dict[str, list[float]] = {}

    def configure(self, endpoint: str, api_key: str, model: str = ""):
        self.endpoint = endpoint
        self.api_key = api_key
        if model:
            self.model = model
        self._cache.clear()

    def is_configured(self) -> bool:
        return bool(self.endpoint and self.api_key)

    def get_embedding(self, text: str) -> list[float] | None:
        """Get embedding for text. Results are cached in-memory per session."""
        if not self.is_configured():
            return None
        cache_key = text[:500]
        if cache_key in self._cache:
            return self._cache[cache_key]
        emb = self._call_api(text)
        if emb:
            self._cache[cache_key] = emb
        return emb

    def _call_api(self, text: str) -> list[float] | None:
        try:
            import urllib.request, json, ssl
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            url = self.endpoint.rstrip("/") + "/v1/embeddings"
            payload = json.dumps({"input": text[:8000], "model": self.model}).encode()
            req = urllib.request.Request(
                url, data=payload,
                headers={"Authorization": f"Bearer {self.api_key}",
                         "Content-Type": "application/json"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
                result = json.loads(resp.read().decode())
                return result["data"][0]["embedding"]
        except Exception:
            return None


# Global embedder instance (shared across calls)
_embedder = Embedder()


def _cosine_sim(a: list[float], b: list[float]) -> float:
    """Cosine similarity between two vectors."""
    import math
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _reciprocal_rank_fusion(
    keyword_results: list[dict],
    semantic_results: list[tuple[str, float]],
    k: int = 60,
) -> list[tuple[str, float]]:
    """
    Reciprocal Rank Fusion: combine ranked lists from keyword and semantic search.
    RRF(score) = sum(1 / (rank + k)) per list.
    """
    fused: dict[str, float] = {}

    for rank, r in enumerate(keyword_results):
        key = r["path"]
        fused[key] = fused.get(key, 0.0) + 1.0 / (rank + k)

    for rank, (path, sem_score) in enumerate(semantic_results):
        fused[path] = fused.get(path, 0.0) + 1.0 / (rank + k)

    return sorted(fused.items(), key=lambda x: x[1], reverse=True)


def _merge_semantic_results(
    keyword_results: list[dict],
    query: str,
    files: list[tuple[Path, str, str]],
) -> list[dict]:
    """
    Compute semantic similarity for top-k keyword results and merge via RRF.
    """
    top_k = min(len(keyword_results), 20)
    top_paths = [r["path"] for r in keyword_results[:top_k]]

    query_emb = _embedder.get_embedding(query)
    if not query_emb:
        return keyword_results

    path_to_file = {str(p): (p, t, c) for p, t, c in files}
    semantic_results: list[tuple[str, float]] = []

    for path_str in top_paths:
        if path_str not in path_to_file:
            continue
        _, title, content = path_to_file[path_str]
        doc_emb = _embedder.get_embedding(title + "\n" + content[:500])
        if not doc_emb:
            continue
        sim = _cosine_sim(query_emb, doc_emb)
        semantic_results.append((path_str, sim))

    fused_ranks = _reciprocal_rank_fusion(keyword_results, semantic_results)

    # Reconstruct full result dicts preserving fused order
    path_to_result = {r["path"]: r for r in keyword_results}
    merged = []
    for path_str, fused_score in fused_ranks:
        if path_str in path_to_result:
            r = dict(path_to_result[path_str])
            r["score"] = fused_score
            merged.append(r)
    return merged


# ── Filename search (find:xxx mode) ──────────────────────────────────────────

def _flatten_all_files(root: Path) -> list[Path]:
    """Recursively collect ALL files (not just .md), skip dotfiles."""
    results: list[Path] = []
    for item in root.rglob("*"):
        if item.is_file() and not item.name.startswith("."):
            results.append(item)
    return results


def _filename_search(query: str, wiki_root: Path) -> list[dict]:
    """
    find:xxx mode — fuzzy filename match over all files in wiki/.
    Score by edit-distance similarity to query.
    """
    query_lower = query.lower()
    results: list[dict] = []

    for sub in ["people", "books", "entities", "concepts", "sources"]:
        d = wiki_root / "wiki" / sub
        if d.exists():
            for fp in _flatten_all_files(d):
                stem = fp.stem.lower()
                score = 0
                if query_lower == stem:
                    score = 300  # exact match
                elif query_lower in stem:
                    score = 150  # substring
                else:
                    # Simple char overlap score
                    score = sum(1 for c in query_lower if c in stem) * 10
                if score > 0:
                    results.append({
                        "path":   str(fp),
                        "title":  fp.stem,
                        "snippet": f"[file] {fp.relative_to(wiki_root)}",
                        "titleMatch": True,
                        "score":  score,
                    })

    return sorted(results, key=lambda r: r["score"], reverse=True)[:_MAX_RESULTS]


# ── Embedding configuration ─────────────────────────────────────────────────────

_EMBEDDER_CONFIG_FILE = ".embedder_config.json"


def _load_embedder_config(wiki_root: Path) -> dict:
    path = wiki_root / _EMBEDDER_CONFIG_FILE
    if path.exists():
        try:
            return json.loads(path.read_text())
        except Exception:
            pass
    return {"endpoint": "", "api_key": "", "model": ""}


def _save_embedder_config(wiki_root: Path, cfg: dict):
    (wiki_root / _EMBEDDER_CONFIG_FILE).write_text(
        json.dumps(cfg, indent=2), encoding="utf-8"
    )


def _do_search_config(args):
    """Handle search-config subcommand: show/set/clear embedding config."""
    wiki_root = Path(args.wiki or str(Path.home() / "wiki")).expanduser()

    if args.clear:
        cfg = {"endpoint": "", "api_key": "", "model": ""}
        _save_embedder_config(wiki_root, cfg)
        _embedder.configure("", "", "")
        print("Embedding configuration cleared.")
        return

    cfg = _load_embedder_config(wiki_root)

    if args.show:
        # Ensure embedder reflects persisted config for the status line
        if cfg.get("endpoint") and cfg.get("api_key"):
            _embedder.configure(cfg["endpoint"], cfg["api_key"], cfg.get("model", ""))
        print(f"endpoint : {cfg.get('endpoint', '') or '(not set)'}")
        print(f"api_key  : {'*' * 8 if cfg.get('api_key') else '(not set)'}")
        print(f"model    : {cfg.get('model', '') or '(not set)'}")
        print(f"status   : {'configured' if _embedder.is_configured() else 'not configured'}")
        return

    updated = False
    if args.endpoint:
        cfg["endpoint"] = args.endpoint
        updated = True
    if args.api_key:
        cfg["api_key"] = args.api_key
        updated = True
    if args.model:
        cfg["model"] = args.model
        updated = True

    if updated:
        _save_embedder_config(wiki_root, cfg)
        _embedder.configure(
            cfg["endpoint"],
            cfg["api_key"],
            cfg.get("model", ""),
        )
        print(f"Embedding configured: endpoint={cfg['endpoint']}  model={cfg.get('model','')}")
    else:
        print("No changes. Use --show, --clear, or provide --endpoint/--api-key/--model.")


def cmd_search(wiki_root: Path, query: str, verbose: bool = False):
    """
    Full-text search over wiki/ subdirectories and raw/sources/.

    Modes:
      plain query      → BM25 text search
      find:xxx         → filename fuzzy search (all file types)
    When embedder is configured → keyword + semantic RRF merge.
    """
    if not query.strip():
        print("Usage: wiki_tool.py search <query> [--verbose]")
        return

    wiki_root = Path(wiki_root)

    # Load saved embedder config if not yet configured
    if not _embedder.is_configured():
        saved = _load_embedder_config(wiki_root)
        if saved.get("endpoint") and saved.get("api_key"):
            _embedder.configure(saved["endpoint"], saved["api_key"], saved.get("model", ""))

    # ── Filename search mode ────────────────────────────────────────────────
    if query.startswith("find:"):
        filename_q = query[5:].strip()
        if verbose:
            print(f"[search] filename mode: {filename_q}", file=sys.stderr)
        results = _filename_search(filename_q, wiki_root)
        if not results:
            print(f"No file matches for: {filename_q}")
            return
        print(f"{len(results)} file match(es) for: {filename_q}\n")
        for r in results:
            print(f"  [{r['score']:4d}] {r['title']}")
            print(f"         {r['path']}")
            print()
        return

    # ── Normal BM25 search ──────────────────────────────────────────────────
    tokens = _tokenize_query(query)

    wiki_files: list[tuple[Path, str, str]] = []
    for sub in ["people", "books", "entities", "concepts", "sources"]:
        d = wiki_root / "wiki" / sub
        if d.exists():
            wiki_files.extend(_flatten_md_files(d))

    sources_dir = wiki_root / "raw" / "sources"
    if sources_dir.exists():
        wiki_files.extend(_flatten_md_files(sources_dir))

    if verbose:
        configured = _embedder.is_configured()
        print(f"[search] tokens={tokens}  files={len(wiki_files)}  embedder={'on' if configured else 'off'}",
              file=sys.stderr)

    results = _search_files(wiki_files, tokens, query)

    # ── Semantic rerank (when embedder configured) ───────────────────────────
    if _embedder.is_configured() and results:
        results = _merge_semantic_results(results, query, wiki_files)
        if verbose:
            print(f"[search] semantic rerank applied", file=sys.stderr)

    if not results:
        print(f"No results for: {query}")
        return

    print(f"{len(results)} result(s) for: {query}\n")
    for r in results:
        print(f"  [{r['score']:5.1f}] {r['title']}")
        print(f"         {r['path']}")
        snippet = r['snippet']
        if len(snippet) > 120:
            snippet = snippet[:120] + "..."
        print(f"  {snippet}")
        print()


# ── Graph ────────────────────────────────────────────────────────────────────────

def cmd_graph(wiki_root: Path):
    """Build and save the knowledge graph."""
    wiki_dir = wiki_root / "wiki"
    wiki_files = [
        f for f in wiki_dir.rglob("*.md")
        if f.name not in ("index.md", "log.md")
    ]

    slug_to_file: dict[str, Path] = {}
    for f in wiki_files:
        slug = f.relative_to(wiki_dir).as_posix().replace(".md", "")
        slug_to_file[slug.lower()] = f
        slug_to_file[f.stem.lower()] = f  # Bug fix #2: short slug

    nodes = []
    edges = []

    for f in wiki_files:
        slug = f.relative_to(wiki_dir).as_posix().replace(".md", "")
        nodes.append({"id": slug, "file": str(f.relative_to(wiki_root))})

    for f in wiki_files:
        source = f.relative_to(wiki_dir).as_posix().replace(".md", "")
        content = read_file(f)
        for m in WIKILINK_RE.finditer(content):
            target = m.group(1).strip().lower()
            if target in slug_to_file:
                target_slug = slug_to_file[target].relative_to(wiki_dir).as_posix().replace(".md", "")
                edges.append({"source": source, "target": target_slug})

    graph = {"nodes": nodes, "edges": edges}
    output = wiki_root / "wiki" / "graph.json"
    write_file(output, json.dumps(graph, indent=2))
    print(f"Graph: {len(nodes)} nodes, {len(edges)} edges -> {output}")

    # Top hub pages
    out_degree: dict[str, int] = {}
    for e in edges:
        out_degree[e["source"]] = out_degree.get(e["source"], 0) + 1
    top = sorted(out_degree.items(), key=lambda x: -x[1])[:20]
    if top:
        print("\nTop hub pages by out-degree:")
        for node, deg in top:
            print(f"  {node}: {deg} outlinks")


# ── CLI ────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Hermes Wiki Tool — file/cache ops for Hermes Agent"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # init
    p = sub.add_parser("init", help="Initialize a new wiki")
    p.add_argument("wiki_root", nargs="?", default=os.environ.get("WIKI_PATH", str(Path.home() / "wiki")))
    p.add_argument("--domain", default="", help="Wiki domain")
    p.add_argument("--wiki", dest="wiki_root_optional", default=None,
                   help="Override wiki root (same as positional arg)")

    # cache-check
    p = sub.add_parser("cache-check", help="Check if source needs re-ingesting")
    p.add_argument("--source", required=True, help="Source file path")
    p.add_argument("--wiki", default=os.environ.get("WIKI_PATH", str(Path.home() / "wiki")))

    # write-blocks
    p = sub.add_parser("write-blocks", help="Parse and write FILE blocks to wiki")
    p.add_argument("--wiki", required=True)
    p.add_argument("--blocks", default="", help="FILE blocks text (or read from stdin)")
    p.add_argument("--source", default="", help="Source filename for cache update")
    p.add_argument("--hash", default="", help="Source content hash for cache")

    # update-index
    p = sub.add_parser("update-index", help="Rebuild wiki/index.md")
    p.add_argument("--wiki", required=True)
    p.add_argument("--paths", default="", help="Comma-separated paths (unused, kept for compat)")

    # append-log
    p = sub.add_parser("append-log", help="Append entry to wiki/log.md")
    p.add_argument("--wiki", required=True)
    p.add_argument("--action", required=True, help="Action text, e.g. 'ingest | article.md'")
    p.add_argument("--details", default="", help="Comma-separated detail lines")

    # lint
    p = sub.add_parser("lint", help="Run structural lint checks")
    p.add_argument("--wiki", default=os.environ.get("WIKI_PATH", str(Path.home() / "wiki")))

    # clean
    p = sub.add_parser("clean", help="Remove orphan files")
    p.add_argument("--wiki", default=os.environ.get("WIKI_PATH", str(Path.home() / "wiki")))

    # search
    p = sub.add_parser("search", help="Full-text search over wiki pages")
    p.add_argument("query", nargs="+", help="Search query string")
    p.add_argument("--wiki", default=os.environ.get("WIKI_PATH", str(Path.home() / "wiki")))
    p.add_argument("--verbose", action="store_true", help="Show tokens and file count")

    # search-config
    p = sub.add_parser("search-config", help="Configure embedding backend for semantic search")
    p.add_argument("--endpoint", default="", help="Embedding API endpoint, e.g. https://api.openai.com/v1")
    p.add_argument("--api-key", default="", help="API key for embedding service")
    p.add_argument("--model", default="", help="Embedding model name")
    p.add_argument("--wiki", default=os.environ.get("WIKI_PATH", str(Path.home() / "wiki")))
    p.add_argument("--show", action="store_true", help="Show current embedding configuration")
    p.add_argument("--clear", action="store_true", help="Clear embedding configuration")

    # graph
    p = sub.add_parser("graph", help="Build knowledge graph")
    p.add_argument("--wiki", default=os.environ.get("WIKI_PATH", str(Path.home() / "wiki")))

    args = parser.parse_args()

    wiki_root = Path(
        getattr(args, "wiki", None) or
        getattr(args, "wiki_root", None) or
        os.environ.get("WIKI_PATH", str(Path.home() / "wiki"))
    ).expanduser()

    if args.cmd == "init":
        wiki = Path(getattr(args, "wiki_root_optional", None) or args.wiki_root).expanduser()
        cmd_init(wiki, getattr(args, "domain", ""))
    elif args.cmd == "cache-check":
        source = Path(args.source).expanduser()
        result = cmd_cache_check(source, wiki_root)
        print(json.dumps(result))
    elif args.cmd == "write-blocks":
        written, warnings = cmd_write_blocks(
            wiki_root,
            blocks_text=args.blocks,
            update_cache=bool(args.source),
            source_file=args.source,
            source_hash=args.hash,
        )
        if warnings:
            sys.exit(1)
    elif args.cmd == "update-index":
        paths = [p.strip() for p in (args.paths or "").split(",") if p.strip()]
        cmd_update_index(wiki_root, paths)
    elif args.cmd == "append-log":
        details = [d.strip() for d in (args.details or "").split(",") if d.strip()]
        cmd_append_log(wiki_root, args.action, details)
    elif args.cmd == "lint":
        issues = cmd_lint(wiki_root)
        sys.exit(1 if issues > 0 else 0)
    elif args.cmd == "clean":
        cmd_clean(wiki_root)
    elif args.cmd == "search":
        q = " ".join(args.query)
        cmd_search(wiki_root, q, verbose=args.verbose)
    elif args.cmd == "search-config":
        _do_search_config(args)
    elif args.cmd == "graph":
        cmd_graph(wiki_root)


if __name__ == "__main__":
    main()
