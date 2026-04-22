# LLM Wiki — Incremental Knowledge Base with AI

```
pip install llm-wiki
```

**LLM Wiki** is an AI-powered incremental knowledge base built on the
[nashsu/llm_wiki](https://github.com/nashsu/llm_wiki) pattern. It ingests
documents, generates structured wiki pages, and provides full-text search —
with Hermes Agent (or any LLM) as the reasoning engine and Python for
all file I/O.

---

## Features

| Feature | Description |
|---------|-------------|
| **7-Step Ingest Pipeline** | Analyse → Generate → Write → Index → Enrich → Lint → Graph |
| **Incremental Intake** | SHA-256 cache — re-ingests only changed sources |
| **Dual Search** | BM25 keyword search + optional semantic reranking (RRF fusion) |
| **CJK Support** | Bigram tokenisation for Chinese / Japanese / Korean text |
| **Wikilink Enrichment** | Auto-links pages using `[[WikiLink]]` notation |
| **Knowledge Graph** | JSON graph with nodes + edges for visualisation |
| **Lint & Clean** | Detect orphan files, broken links, missing outlinks |

---

## Quick Start

### 1. Install

```bash
pip install llm-wiki
```

### 2. Initialise a wiki

```bash
python -m llm_wiki init /path/to/your-wiki --domain "AI Research"
```

This creates:

```
your-wiki/
├── wiki/                # All wiki content lives here
│   ├── people/
│   ├── books/
│   ├── concepts/
│   ├── entities/
│   ├── sources/
│   ├── queries/
│   ├── comparisons/
│   ├── synthesis/
│   ├── index.md         # Global page index
│   └── log.md           # Ingest history + SHA-256 hashes
├── schema.md            # Page-type definitions
├── purpose.md           # Why this wiki exists
└── .wiki-cache.json     # Ingest cache (auto-generated)
```

### 3. Ingest a document

```bash
python -m llm_wiki ingest \
  --source /path/to/article.md \
  --wiki /path/to/your-wiki
```

The ingest pipeline:

```
Step 0  Read wiki context (schema.md + index.md)
Step 1  Cache check — skip if source unchanged
Step 2  LLM Analysis — extract people / books / entities
Step 3  LLM Generation — produce wiki page blocks
Step 4  Write blocks to wiki/wiki/
Step 5  Update index.md + append log.md
Step 6  Wikilink enrichment (optional)
Step 7  Lint + Graph
```

### 4. Search

```bash
# Keyword search (BM25)
python -m llm_wiki search "贝叶斯推断" --wiki /path/to/your-wiki

# Filename search
python -m llm_wiki search "find:bayesian" --wiki /path/to/your-wiki

# Verbose mode (shows score + snippet)
python -m llm_wiki search "贝叶斯" --wiki /path/to/your-wiki --verbose
```

### 5. Configure semantic search (optional)

```bash
# Show current config
python -m llm_wiki search-config --show --wiki /path/to/your-wiki

# Set LM Studio endpoint
python -m llm_wiki search-config \
  --endpoint "http://localhost:1234/v1/embeddings" \
  --api-key "lm-studio" \
  --model "text-embedding-ada-002" \
  --wiki /path/to/your-wiki
```

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                        Hermes Agent                          │
│   (or any LLM — Claude, GPT-4, MiniMax, local model)        │
│                                                              │
│  ┌─────────────┐   ┌──────────────┐   ┌──────────────────┐ │
│  │  Analysis   │ → │  Generation  │ → │  Enrichment      │ │
│  │  (JSON)     │   │  (---FILE:---)│   │  (Wikilinks)    │ │
│  └─────────────┘   └──────────────┘   └──────────────────┘ │
└──────────────────────────┬──────────────────────────────────┘
                           │ Python tools (no LLM needed)
     ┌─────────────────────┼─────────────────────┐
     ▼                     ▼                     ▼
┌─────────┐          ┌──────────┐         ┌─────────┐
│  init   │          │ write-   │         │  lint   │
│  cache- │          │ blocks   │         │  graph  │
│  check  │          │ update-  │         │  clean  │
│  search │          │ index    │         │         │
└─────────┘          └──────────┘         └─────────┘
                           │
                           ▼
                    ┌──────────────────┐
                    │   wiki/           │
                    │   people/         │
                    │   books/          │
                    │   concepts/       │
                    │   entities/       │
                    │   sources/        │
                    │   index.md        │
                    │   log.md          │
                    └──────────────────┘
```

---

## CLI Reference

```text
usage: llm_wiki <command> [options]

commands:
  init            Create wiki directory structure
  ingest          Run full 7-step ingest pipeline
  cache-check     SHA256 check — skip unchanged sources
  write-blocks    Parse ---FILE:--- blocks, write wiki pages
  update-index    Rebuild wiki/index.md from disk
  append-log      Append entry to wiki/log.md
  lint            Structural health checks
  clean           Remove orphan files detected by lint
  search          Full-text search (BM25 + optional semantic)
  search-config   Show / set embedding backend
  graph           Build wiki/graph.json
```

---

## Page Types

| Type | Directory | Purpose |
|------|-----------|---------|
| `person` | `wiki/people/` | Biographies, authors, researchers |
| `book` | `wiki/books/` | Books and publications |
| `entity` | `wiki/entities/` | Orgs, tools, products, datasets |
| `concept` | `wiki/concepts/` | Ideas, techniques, frameworks |
| `source` | `wiki/sources/` | Papers, articles, talks |
| `query` | `wiki/queries/` | Open questions under investigation |
| `comparison` | `wiki/comparisons/` | Side-by-side analyses |
| `synthesis` | `wiki/synthesis/` | Cross-cutting conclusions |

---

## License

MIT — based on [nashsu/llm_wiki](https://github.com/nashsu/llm_wiki).
