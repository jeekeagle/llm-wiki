#!/usr/bin/env python3
"""
hermes_ingest.py — End-to-end wiki ingest workflow

7-Step Pipeline (nashsu/llm_wiki pattern, Hermes as LLM engine):

  Step 0: Read context (schema.md + index.md)
  Step 1: cache-check  → skip if hit
  Step 2: LLM Analysis  → structured JSON
  Step 3: LLM Generation → ---FILE:--- blocks
  Step 4: write-blocks → wiki files written
  Step 5: update-index + append-log
  Step 6: wikilink enrichment (per page)
  Step 7: lint + graph

Usage:
  python hermes_ingest.py ingest --source /path/to/article.md [--wiki /path/to/wiki]
  python hermes_ingest.py init --wiki /path/to/wiki --domain "AI Research"
"""

import argparse
import json
import os
import sys
import time
import urllib.request
import urllib.error
from datetime import date
from pathlib import Path

# Local imports
from wiki_tool import (
    cmd_cache_check, cmd_write_blocks, cmd_update_index,
    cmd_append_log, cmd_lint, cmd_graph, cmd_init,
    load_cache, save_cache, sha256_content, read_file, write_file, Path,
)
from prompts import (
    build_analysis_prompt, build_generation_prompt, build_enrichment_prompt,
)

# ── LLM Call ──────────────────────────────────────────────────────────────────
#
# NOTE: This module exposes LLM call helpers. In production, the Hermes Agent
# orchestrates these calls directly in conversation — prompts are rendered by
# the agent, LLM invoked in the same session, then Python tools are invoked
# via terminal() to write results to disk.
#
# For standalone testing (outside agent context), set MINIMAX_API_KEY.
# When running inside Hermes Agent, the agent handles LLM calls itself.

LLM_URL = "https://api.minimax.chat/v1/chat/completions"
LLM_MODEL = "MiniMax-M2.7"


def llm_complete(prompt: str, system: str = "", model: str = LLM_MODEL,
                 temperature: float = 0.7, max_tokens: int = 8192) -> str:
    """
    Call MiniMax chat API. Returns the assistant's message content.
    Reads API key from environment variable GETNOTE_API_KEY or MINIMAX_API_KEY.
    """
    api_key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("GETNOTE_API_KEY", "")
    if not api_key:
        print("ERROR: MINIMAX_API_KEY or GETNOTE_API_KEY not set", file=sys.stderr)
        sys.exit(1)

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }

    req = urllib.request.Request(
        LLM_URL,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            result = json.loads(resp.read())
            return result["choices"][0]["message"]["content"].strip()
    except urllib.error.HTTPError as e:
        body = e.read().decode() if e.fp else ""
        print(f"LLM API error {e.code}: {body[:500]}", file=sys.stderr)
        sys.exit(1)


def llm_json(prompt: str, system: str = "", model: str = LLM_MODEL) -> dict:
    """Call LLM and parse response as JSON."""
    raw = llm_complete(prompt, system, model, temperature=0.3, max_tokens=4096)
    # Strip markdown code fences if present
    stripped = raw.strip()
    if stripped.startswith("```"):
        lines = stripped.split("\n")
        stripped = "\n".join(lines[1:-1])
    return json.loads(stripped)


# ── Step 0: Read Context ──────────────────────────────────────────────────────

def read_context(wiki_root: Path) -> tuple[str, str, str, str]:
    """Return (schema, index, overview, purpose)."""
    schema_path = wiki_root / "schema.md"
    index_path = wiki_root / "wiki" / "index.md"
    overview_path = wiki_root / "wiki" / "overview.md"
    purpose_path = wiki_root / "purpose.md"

    schema = read_file(schema_path) if schema_path.exists() else ""
    index = read_file(index_path) if index_path.exists() else ""
    overview = read_file(overview_path) if overview_path.exists() else ""
    purpose = read_file(purpose_path) if purpose_path.exists() else ""

    return schema, index, overview, purpose


# ── Step 1: Cache Check ────────────────────────────────────────────────────────

def step_cache_check(source_path: Path, wiki_root: Path) -> bool:
    """
    Returns True if cache hit (skip ingest), False if cache miss (proceed).
    """
    source = Path(source_path).expanduser()
    result = cmd_cache_check(source, wiki_root)
    if result.get("status") == "hit":
        print(f"[Step 1] Cache HIT — skipping. Files: {result.get('files')}")
        return True
    print(f"[Step 1] Cache MISS — will ingest.")
    return False


# ── Step 2: Analysis ──────────────────────────────────────────────────────────

def step_analysis(source_content: str, source_name: str,
                  schema: str, index: str, purpose: str) -> dict:
    """
    Call LLM to produce structured analysis JSON.
    Uses Two-Step CoT: analysis prompt first, no generation yet.
    Aligns with nashsu/llm_wiki buildAnalysisPrompt structure.
    """
    print("[Step 2] Running LLM Analysis...")

    system = (
        "You are a precise knowledge extraction system. "
        "Extract structured information from the provided document. "
        "Only output JSON. Do not invent information not present in the source."
    )

    # Build context sections (matching nashsu: purpose + index injected into prompt)
    ctx_parts = []
    if purpose:
        ctx_parts.append(f"## Wiki Purpose\n{purpose}")
    if schema:
        ctx_parts.append(f"## Wiki Schema\n{schema}")
    if index:
        ctx_parts.append(f"## Current Wiki Index\n{index}")
    context_section = "\n\n".join(ctx_parts)

    prompt_body = build_analysis_prompt(source_content)
    prompt = f"{context_section}\n\n{prompt_body}" if context_section else prompt_body

    start = time.time()
    analysis = llm_json(prompt, system)
    print(f"[Step 2] Analysis complete in {time.time()-start:.1f}s")

    # Validate: align with nashsu's expected analysis keys
    required_keys = {"people", "books", "entities", "concepts", "main_arguments", "connections",
                     "contradictions", "recommendations", "open_questions", "multi_source_pages"}
    missing = required_keys - set(analysis.keys())
    if missing:
        print(f"[Step 2] WARNING: missing keys in analysis: {missing}", file=sys.stderr)

    return analysis


# ── Step 3: Generation ────────────────────────────────────────────────────────

def step_generation(analysis: dict, source_name: str, today: str,
                    schema: str, index: str, overview: str = "",
                    purpose: str = "") -> str:
    """
    Call LLM to generate wiki pages from analysis.
    Second step of Two-Step CoT.
    """
    print("[Step 3] Running LLM Generation...")

    system = (
        "You are a precise wiki writer. "
        "Follow the schema and format rules exactly. "
        "Write all pages using ---FILE:--- blocks only. "
        "No preamble. No commentary. Start directly with ---FILE:."
    )

    analysis_json = json.dumps(analysis, indent=2, ensure_ascii=False)
    prompt_body = build_generation_prompt(analysis_json, source_name, today)

    # Build context (matching nashsu: schema + index + overview + purpose injected)
    ctx_parts = []
    if purpose:
        ctx_parts.append(f"## Wiki Purpose\n{purpose}")
    if schema:
        ctx_parts.append(f"## Wiki Schema\n{schema}")
    if index:
        ctx_parts.append(f"## Current Wiki Index\n{index}")
    if overview:
        ctx_parts.append(f"## Current Overview\n{overview}")
    context_section = "\n\n".join(ctx_parts)

    prompt = f"{context_section}\n\n{prompt_body}" if context_section else prompt_body

    start = time.time()
    blocks_text = llm_complete(prompt, system, temperature=0.5, max_tokens=16384)
    print(f"[Step 3] Generation complete in {time.time()-start:.1f}s")

    # Print block count estimate
    import re
    count = len(re.findall(r"^---FILE:", blocks_text, re.MULTILINE))
    print(f"[Step 3] Generated ~{count} FILE blocks")

    return blocks_text


# ── Step 4: Write Blocks ───────────────────────────────────────────────────────

def step_write_blocks(wiki_root: Path, blocks_text: str,
                      source_file: str, content_hash: str) -> list[str]:
    """
    Parse ---FILE:--- blocks and write to wiki.
    Returns list of written file paths.
    """
    print("[Step 4] Writing FILE blocks to wiki...")
    written, warnings = cmd_write_blocks(
        wiki_root,
        blocks_text=blocks_text,
        update_cache=True,
        source_file=source_file,
        source_hash=content_hash,
    )

    if warnings:
        print("[Step 4] Warnings during write:")
        for w in warnings:
            print(f"  - {w}")

    print(f"[Step 4] Wrote {len(written)} files.")
    return written


# ── Step 5: Index + Log ───────────────────────────────────────────────────────

def step_update_index_and_log(wiki_root: Path, written: list[str], action: str):
    """Rebuild index and append log entry."""
    print("[Step 5] Updating index and log...")
    cmd_update_index(wiki_root, written)
    cmd_append_log(wiki_root, action, [f"Written: {p}" for p in written])
    print("[Step 5] Done.")


# ── Step 6: Wikilink Enrichment ───────────────────────────────────────────────

def step_enrichment(wiki_root: Path) -> int:
    """
    Per-page wikilink enrichment. LLM suggests {term, target} pairs,
    Python does the actual text replacement.
    Returns number of pages enriched.
    """
    print("[Step 6] Wikilink enrichment...")
    wiki_dir = wiki_root / "wiki"

    # Collect all existing pages for the prompt
    all_pages = []
    for f in sorted(wiki_dir.rglob("*.md")):
        if f.name in ("index.md", "log.md", "overview.md"):
            continue
        slug = f.relative_to(wiki_dir).as_posix().replace(".md", "")
        all_pages.append(slug)

    if not all_pages:
        print("[Step 6] No pages to enrich.")
        return 0

    pages_list = "\n".join(f"- {s}" for s in all_pages)

    enriched_count = 0
    for f in sorted(wiki_dir.rglob("*.md")):
        if f.name in ("index.md", "log.md", "overview.md"):
            continue
        slug = f.relative_to(wiki_dir).as_posix().replace(".md", "")
        content = read_file(f)

        # Skip very short pages
        if len(content) < 200:
            continue

        print(f"  Enriching: {slug}")
        prompt = build_enrichment_prompt(pages_list, content)

        system = (
            "You are a wikilink enrichment system. "
            "Analyze the page and suggest additional wikilinks to add. "
            "Only link to pages that already exist in the wiki."
        )

        try:
            raw = llm_complete(prompt, system, temperature=0.3, max_tokens=2048)
            # Strip code fences
            stripped = raw.strip()
            if stripped.startswith("```"):
                lines = stripped.split("\n")
                stripped = "\n".join(lines[1:-1])

            pairs = json.loads(stripped)
            if not pairs:
                continue

            # Apply replacements (Python side, not LLM side — prevents content drift)
            new_content = content
            for item in pairs:
                term = item.get("term", "")
                target = item.get("target", "")
                if not term or not target:
                    continue
                # Replace first occurrence of term (case-sensitive, whole word)
                import re
                pattern = re.compile(rf'\b({re.escape(term)})\b')
                replacement = f'[[{target}]]'
                new_content, n = pattern.subn(replacement, new_content, count=1)
                if n > 0:
                    print(f"    + {term} -> [[{target}]]")

            if new_content != content:
                write_file(f, new_content)
                enriched_count += 1

        except Exception as e:
            print(f"    [WARN] Enrichment failed for {slug}: {e}")
            continue

    print(f"[Step 6] Enriched {enriched_count} pages.")
    return enriched_count


# ── Step 7: Lint + Graph ─────────────────────────────────────────────────────

def step_lint_and_graph(wiki_root: Path) -> dict:
    """Run lint and build graph. Returns lint issue count."""
    print("[Step 7] Lint + Graph...")

    issues = cmd_lint(wiki_root)
    if issues > 0:
        print(f"[Step 7] Lint found {issues} issues (run 'clean' to fix orphans)")

    cmd_graph(wiki_root)
    print("[Step 7] Done.")
    return {"issues": issues}


# ── Main Ingest Flow ───────────────────────────────────────────────────────────

def ingest(source_path: str, wiki_root: Path, skip_enrichment: bool = False,
           skip_cache: bool = False):
    """
    Full 7-step ingest pipeline.
    """
    source = Path(source_path).expanduser()
    if not source.exists():
        print(f"Source not found: {source}", file=sys.stderr)
        sys.exit(1)

    source_name = source.name
    content = read_file(source)
    content_hash = sha256_content(content)
    today = date.today().isoformat()

    wiki_root = Path(wiki_root).expanduser()
    if not wiki_root.exists():
        print(f"Wiki not found at {wiki_root}. Run 'init' first.", file=sys.stderr)
        sys.exit(1)

    # Step 0: Read context
    print("[Step 0] Reading wiki context...")
    schema, index, overview, purpose = read_context(wiki_root)

    # Step 1: Cache
    if not skip_cache:
        if step_cache_check(source, wiki_root):
            return  # Cache hit — nothing to do

    # Steps 2+3: Two-Step CoT
    analysis = step_analysis(content, source_name, schema, index, purpose)
    blocks_text = step_generation(analysis, source_name, today, schema, index, overview, purpose)

    # Step 4: Write blocks
    written = step_write_blocks(wiki_root, blocks_text, source_name, content_hash)

    if not written:
        print("[Step 4] No files written — aborting pipeline.")
        return

    # Step 5: Index + Log
    step_update_index_and_log(wiki_root, written, f"ingest | {source_name}")

    # Step 6: Enrichment
    if not skip_enrichment:
        step_enrichment(wiki_root)

    # Step 7: Lint + Graph
    result = step_lint_and_graph(wiki_root)

    print(f"\n✅ Ingest complete. {len(written)} pages written.")
    if result["issues"] > 0:
        print(f"⚠️  Lint found {result['issues']} issues — run: wiki_tool.py clean --wiki {wiki_root}")


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Hermes Wiki Ingest — 7-step pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # init
    p = sub.add_parser("init", help="Initialize a new wiki")
    p.add_argument("--wiki", required=True)
    p.add_argument("--domain", default="", help="Wiki domain description")

    # ingest
    p = sub.add_parser("ingest", help="Ingest a source document into the wiki")
    p.add_argument("--source", required=True, help="Source file path (.md, .txt, etc.)")
    p.add_argument("--wiki", required=True, help="Wiki root directory")
    p.add_argument("--skip-enrichment", action="store_true", help="Skip wikilink enrichment step")
    p.add_argument("--skip-cache", action="store_true", help="Skip cache check")

    args = parser.parse_args()

    if args.cmd == "init":
        cmd_init(Path(args.wiki), args.domain)
    elif args.cmd == "ingest":
        ingest(args.source, args.wiki,
                skip_enrichment=args.skip_enrichment,
                skip_cache=args.skip_cache)


if __name__ == "__main__":
    main()
