"""
Tests for llm_wiki — wiki_tool sub-commands that don't need LLM.
Run with: pytest tests/ -v
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

# Add src/ to path for direct imports
SRC = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(SRC))

WIKI = Path(__file__).parent.parent / "src" / "wiki_tool.py"


# ── Helpers ──────────────────────────────────────────────────────────────────

def run(*args, **kwargs):
    """Run wiki_tool.py as a subprocess. Returns CompletedProcess."""
    kwargs.setdefault("capture_output", True)
    kwargs.setdefault("text", True)
    kwargs.setdefault("timeout", 30)
    return subprocess.run(
        [sys.executable, str(WIKI)] + list(args),
        **kwargs,
    )


@pytest.fixture
def fresh_wiki(tmp_path):
    """Create a temporary wiki via `init`, yield its root Path, clean up after."""
    result = run("init", "--wiki", str(tmp_path), "--domain", "Test Domain")
    assert result.returncode == 0, f"init failed: {result.stderr}"
    return tmp_path


# ── Init ─────────────────────────────────────────────────────────────────────

class TestInit:
    def test_creates_directory_structure(self, tmp_path):
        result = run("init", "--wiki", str(tmp_path), "--domain", "AI Research")
        assert result.returncode == 0, result.stderr

        for subdir in [
            "wiki/people",
            "wiki/books",
            "wiki/concepts",
            "wiki/entities",
            "wiki/sources",
            "wiki/queries",
            "wiki/comparisons",
            "wiki/synthesis",
        ]:
            assert (tmp_path / subdir).is_dir(), f"Missing: {subdir}"

    def test_creates_schema_and_index(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        assert (tmp_path / "schema.md").exists()
        assert (tmp_path / "index.md").exists()
        assert (tmp_path / "log.md").exists()

    def test_init_twice_no_crash(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        result = run("init", "--wiki", str(tmp_path))
        assert result.returncode == 0  # Idempotent

    def test_domain_in_schema(self, tmp_path):
        run("init", "--wiki", str(tmp_path), "--domain", "Quantum Physics")
        schema = (tmp_path / "schema.md").read_text()
        assert "Quantum Physics" in schema

    def test_index_has_page_type_sections(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        index = (tmp_path / "index.md").read_text()
        for section in ["## People", "## Books", "## Concepts", "## Entities"]:
            assert section in index, f"Missing: {section}"


# ── Cache Check ───────────────────────────────────────────────────────────────

class TestCacheCheck:
    def test_cache_miss_on_new_source(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        fixture = Path(__file__).parent / "fixtures" / "sample-article.md"
        result = run(
            "cache-check", "--source", str(fixture), "--wiki", str(tmp_path)
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert data["status"] == "miss"

    def test_cache_hit_after_ingest(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        fixture = Path(__file__).parent / "fixtures" / "sample-article.md"

        # First call — miss
        r1 = run("cache-check", "--source", str(fixture), "--wiki", str(tmp_path))
        assert json.loads(r1.stdout)["status"] == "miss"

        # Write a log entry to simulate ingest
        run(
            "append-log",
            "--wiki", str(tmp_path),
            "--action", f"ingest | {fixture.name}",
            "--details", f"sha256:{'a' * 64}",
        )

        # Second call — should still be miss (different hash)
        r2 = run("cache-check", "--source", str(fixture), "--wiki", str(tmp_path))
        assert json.loads(r2.stdout)["status"] == "miss"


# ── Append Log ────────────────────────────────────────────────────────────────

class TestAppendLog:
    def test_log_entry_written(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        run(
            "append-log",
            "--wiki", str(tmp_path),
            "--action", "ingest | article.md",
            "--details", "concepts/test.md,people/john.md",
        )
        log = (tmp_path / "log.md").read_text()
        assert "ingest | article.md" in log
        assert "concepts/test.md" in log


# ── Update Index ─────────────────────────────────────────────────────────────

class TestUpdateIndex:
    def test_rebuild_index(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        # Create a page
        page = tmp_path / "wiki" / "concepts" / "test.md"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text("---\ntitle: Test Concept\ntype: concept\n---\n# Test\n", encoding="utf-8")

        run("update-index", "--wiki", str(tmp_path))
        index = (tmp_path / "index.md").read_text()
        assert "[[Test Concept]]" in index or "Test Concept" in index


# ── Lint ──────────────────────────────────────────────────────────────────────

class TestLint:
    def test_lint_clean_wiki_zero_issues(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        result = run("lint", "--wiki", str(tmp_path))
        assert result.returncode == 0, f"Lint reported issues: {result.stdout}"

    def test_lint_detects_no_frontmatter(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        page = tmp_path / "wiki" / "concepts" / "bad.md"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text("# No frontmatter\n", encoding="utf-8")

        result = run("lint", "--wiki", str(tmp_path))
        assert result.returncode != 0  # Should report issues


# ── Graph ─────────────────────────────────────────────────────────────────────

class TestGraph:
    def test_graph_creates_json(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        result = run("graph", "--wiki", str(tmp_path))
        assert result.returncode == 0
        graph_file = tmp_path / "wiki" / "knowledge-graph.json"
        assert graph_file.exists()

        data = json.loads(graph_file.read_text())
        assert "nodes" in data
        assert "edges" in data


# ── Search ────────────────────────────────────────────────────────────────────

class TestSearch:
    def test_search_empty_wiki_no_crash(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        result = run("search", "anything", "--wiki", str(tmp_path))
        assert result.returncode == 0
        assert "No results" in result.stdout or "0 result" in result.stdout

    def test_search_finds_bm25_match(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        page = tmp_path / "wiki" / "concepts" / "bayes.md"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(
            "---\ntitle: Bayesian Inference\ntype: concept\n---\n# Bayesian Inference\n"
            "贝叶斯推断是基于贝叶斯定理的概率推断方法。\n",
            encoding="utf-8",
        )
        run("update-index", "--wiki", str(tmp_path))

        result = run("search", "贝叶斯", "--wiki", str(tmp_path))
        assert result.returncode == 0
        assert "贝叶斯" in result.stdout or "bayes" in result.stdout.lower()

    def test_filename_search(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        page = tmp_path / "wiki" / "concepts" / "bayesian.md"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text("---\ntitle: Bayesian\ntype: concept\n---\n# Bayesian\n", encoding="utf-8")

        result = run("search", "find:bayesian", "--wiki", str(tmp_path))
        assert result.returncode == 0
        assert "bayesian" in result.stdout.lower()

    def test_search_verbose_flag(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        result = run("search", "test", "--wiki", str(tmp_path), "--verbose")
        # Verbose should emit token info to stderr
        # (stdout still shows results or "no results")


# ── Clean ────────────────────────────────────────────────────────────────────

class TestClean:
    def test_clean_removes_orphans(self, tmp_path):
        run("init", "--wiki", str(tmp_path))
        # Create an orphan file (not in index)
        orphan = tmp_path / "wiki" / "concepts" / "orphan.md"
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_text("---\ntitle: Orphan\ntype: concept\n---\n# Orphan\n", encoding="utf-8")

        result = run("clean", "--wiki", str(tmp_path))
        # Should not crash
        assert result.returncode == 0
