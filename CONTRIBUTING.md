# Contributing to llm-wiki

Thank you for your interest in contributing!

## Development Setup

```bash
# Clone the repo
git clone https://github.com/your-org/llm-wiki.git
cd llm-wiki

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install in editable mode with dev dependencies
pip install -e ".[dev]"

# Copy environment file
cp .env.example .env
# Edit .env and add your LLM API key
```

## Running Tests

```bash
# Unit tests (no LLM needed)
pytest tests/test_wiki_tool.py -v

# With coverage
pip install pytest-cov
pytest tests/ -v --cov=src --cov-report=term-missing
```

## Code Quality

```bash
# Lint
ruff check src/

# Format
ruff format src/

# Type check (optional)
pip install pyright
pyright src/
```

## Project Structure

```
llm-wiki/
├── src/
│   ├── llm_wiki/
│   │   ├── __init__.py       # Package init + version
│   │   ├── __main__.py       # Unified CLI entry (python -m llm_wiki)
│   │   ├── wiki_tool.py      # File I/O tools (init, search, lint, graph…)
│   │   ├── ingest.py         # 7-step ingest pipeline (LLM-powered)
│   │   └── prompts.py        # LLM prompt templates
│   └── (at package root: wiki_tool.py, ingest.py, prompts.py)
├── tests/
│   ├── test_wiki_tool.py     # Unit tests for file I/O commands
│   └── fixtures/
│       └── sample-article.md # Sample article for integration tests
├── scripts/                  # Dev helper scripts
├── pyproject.toml           # Package configuration
└── .env.example             # Environment variable template
```

## Adding a New CLI Command

1. Add the command function in `src/wiki_tool.py` (for file-I/O only)
   or `src/ingest.py` (for LLM-powered commands).
2. Register the subparser in `wiki_tool.py`'s `main()` or `ingest.py`'s `main()`.
3. Add tests in `tests/test_wiki_tool.py`.
4. Update `README.md` CLI reference table.

## Adding a New Page Type

1. Add the directory in `DEFAULT_SCHEMA` (`src/wiki_tool.py`, `cmd_init`).
2. Add the section header in `DIR_TO_SECTION` and `SECTION_ORDER`.
3. Update `README.md` Page Types table.
4. Add a test case in `tests/test_wiki_tool.py`.

## Submitting Changes

1. Fork the repository.
2. Create a feature branch: `git checkout -b feat/your-feature`.
3. Make your changes and add tests.
4. Ensure `pytest tests/test_wiki_tool.py` passes.
5. Push and open a Pull Request.
