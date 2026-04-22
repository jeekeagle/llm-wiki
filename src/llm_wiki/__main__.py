"""
llm_wiki.__main__ — entry point for `python -m llm_wiki`.

Provides a unified CLI that dispatches to either wiki_tool or ingest
depending on the first argument::

    python -m llm_wiki init /path/to/wiki
    python -m llm_wiki search "query" --wiki /path/to/wiki
    python -m llm_wiki ingest --source article.md --wiki /path/to/wiki
    python -m llm_wiki graph --wiki /path/to/wiki
"""

import sys
from pathlib import Path

# Ensure src/ is on sys.path so we can import wiki_tool / ingest directly
_SRC = Path(__file__).parent
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


def main():
    if len(sys.argv) < 2:
        # No sub-command given — print help and exit
        print("llm_wiki: unified CLI for wiki_tool and ingest pipelines")
        print()
        print("Usage:")
        print("  python -m llm_wiki <command> [options]")
        print()
        print("Wiki-tool commands (file I/O, no LLM):")
        print("  init, cache-check, write-blocks, update-index, append-log,")
        print("  lint, clean, search, search-config, graph")
        print()
        print("Ingest commands (require LLM API):")
        print("  ingest, analyze, generate, enrich")
        print()
        print("Examples:")
        print("  python -m llm_wiki init /wiki --domain 'AI Research'")
        print("  python -m llm_wiki search 'bayesian' --wiki /wiki")
        print("  python -m llm_wiki ingest --source article.md --wiki /wiki")
        sys.exit(0)

    cmd = sys.argv[1]

    # ── Ingest sub-commands (LLM-powered) ──────────────────────────────────
    if cmd in ("ingest", "analyze", "generate", "enrich"):
        from ingest import main as ingest_main
        ingest_main()

    # ── Wiki-tool sub-commands (pure file I/O) ──────────────────────────────
    elif cmd in (
        "init", "cache-check", "write-blocks", "update-index",
        "append-log", "lint", "clean", "search", "search-config", "graph",
    ):
        # Strip cmd from argv so wiki_tool sees the right args
        sys.argv[0] = f"{sys.argv[0]} {cmd}"
        from wiki_tool import main as wiki_tool_main
        wiki_tool_main()

    else:
        print(f"Unknown command: {cmd}", file=sys.stderr)
        print("Run `python -m llm_wiki` with no args to see available commands.")
        sys.exit(1)


if __name__ == "__main__":
    main()
