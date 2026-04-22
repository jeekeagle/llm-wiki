# Hermes Wiki Ingest Prompts
# Two-Step CoT: Step 2 = Analysis, Step 3 = Generation
# Alignment reference: nashsu/llm_wiki src/lib/ingest.ts buildAnalysisPrompt + buildGenerationPrompt

from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
# Step 0 — Read Context (bundled into the workflow prompt, not a separate call)
# ─────────────────────────────────────────────────────────────────────────────
# Read: wiki/schema.md, wiki/index.md, wiki/overview.md, raw/<source>
# Pass their content as context to Step 2 and Step 3.

# ─────────────────────────────────────────────────────────────────────────────
# Step 2 — Analysis Prompt (Structure Extraction)
# ─────────────────────────────────────────────────────────────────────────────
# MANDATORY: Read wiki/schema.md AND wiki/index.md BEFORE this prompt.
# Then feed the raw source content. Do NOT skip the reading step.

ANALYSIS_PROMPT = """\
## Task: Structured Analysis of Source Material

You are an expert research analyst. Read the source document and produce a structured analysis.

You must first READ the wiki schema and existing index to understand conventions.
(Those were provided as context — if empty, assume general-purpose defaults.)

Now analyze the following source document:

---
{content}
---

## Output Schema

Produce a JSON object with exactly these fields:

```json
{{
  "people": [
    {{
      "name": "full name",
      "profession": "e.g., physicist, author, CEO",
      "role": "central | peripheral",
      "likely_exists": true,
      "summary": "2-3 sentence description"
    }}
  ],
  "books": [
    {{
      "name": "book title",
      "author": "author name",
      "likely_exists": true,
      "summary": "2-3 sentence description",
      "key_themes": ["theme 1", "theme 2"]
    }}
  ],
  "concepts": [
    {{
      "name": "concept name",
      "definition": "brief definition",
      "why_matters": "why this matters in the source",
      "likely_exists": true,
      "key_points": ["point 1", "point 2"]
    }}
  ],
  "main_arguments": [
    {{
      "claim": "specific, falsifiable claim or result",
      "evidence": "what evidence supports it",
      "strength": "strong | moderate | weak"
    }}
  ],
  "connections": [
    {{
      "existing_page": "slug or title of existing wiki page",
      "relationship": "strengthens | challenges | extends | part-of | related-to",
      "explanation": "how they connect"
    }}
  ],
  "contradictions": [
    {{
      "claim_a": "first claim",
      "claim_b": "second claim",
      "explanation": "why they conflict",
      "page_slugs": ["page-1", "page-2"]
    }}
  ],
  "recommendations": [
    {{
      "action": "create-page | update-page | explore | flag",
      "target": "page slug or topic",
      "rationale": "why this is recommended",
      "priority": "high | medium | low"
    }}
  ],
  "open_questions": [
    {{
      "question": "open question worth investigating",
      "why_matters": "why this is worth flagging"
    }}
  ],
  "multi_source_pages": [
    {{
      "slug": "shared-concept-slug",
      "reason": "why multiple sources contribute to the same page"
    }}
  ]
}}
```

## Rules

1. **Entities**: List organizations, products, technologies, datasets, and other non-person/non-book entities. Flag role (central vs. peripheral) and whether it likely already exists in the wiki.
2. **Books**: List books mentioned or discussed in the source. Include author name, publication year if known. Flag whether it likely already exists.
3. **People**: List people mentioned. Flag role (central vs. peripheral) and whether it likely already exists.
4. **Concepts**: List theories, methods, techniques, phenomena. Include definition and why it matters.
5. **Main Arguments**: What are the core claims/results? What evidence supports them? How strong?
6. **Connections**: What existing pages does this source relate to? Does it strengthen, challenge, or extend existing knowledge?
7. **Contradictions**: Flag conflicts with existing wiki content and internal tensions.
8. **Recommendations**: What wiki pages should be created or updated? What to emphasize vs. de-emphasize? (ALWAYS include this section)
9. **Open Questions**: Flag genuinely open questions worth tracking. (ALWAYS include this section)
10. **Multi-source pages**: If this source shares a topic with an existing wiki page, note it.
11. **No invented data**: Only use information present in the source.

Output JSON only. No preamble, no commentary.\
"""


# ─────────────────────────────────────────────────────────────────────────────
# Step 3 — Generation Prompt (Wiki Page Writing)
# ─────────────────────────────────────────────────────────────────────────────
# IMPORTANT: The Generation prompt receives BOTH the analysis JSON AND the
# original source content, plus schema/index/overview context.
# Reference: nashsu/llm_wiki buildGenerationPrompt lines 636-752.

GENERATION_PROMPT = """\
## Task: Write Wiki Pages from Structured Analysis

You are a wiki maintainer. Based on the analysis provided, generate wiki files.

You MUST have already read wiki/schema.md, wiki/index.md, and wiki/overview.md as context.
If you did not, do so before writing any pages.

## Input: Analysis Results

```json
{analysis_json}
```

## Source Metadata
- **Source file**: `{source_name}`
- **Ingest date**: {today}

## Mandatory Pages to Generate

Your output MUST contain FILE blocks for ALL of the following:

1. **Source summary page** at `wiki/sources/{source_base_name}.md` (MUST use this exact path — replace `{source_base_name}` with the source filename without extension)
2. **People pages** in `wiki/people/` for each person identified in the analysis (type: person)
3. **Book pages** in `wiki/books/` for each book identified in the analysis (type: book)
4. **Entity pages** in `wiki/entities/` for organizations, products, technologies, and other non-person/non-book entities (type: entity)
5. **Concept pages** in `wiki/concepts/` for theories, methods, techniques, phenomena (type: concept)
6. **Updated wiki/index.md** — add new entries to existing categories, preserve ALL existing entries
7. **Updated wiki/overview.md** — a comprehensive 2-5 paragraph overview of ALL topics in the wiki, updated to reflect the newly ingested source
8. **Log entry for wiki/log.md** — just the new entry to append (format: `## [YYYY-MM-DD] ingest | Title`)

## Frontmatter Rules (CRITICAL)

Every page MUST have YAML frontmatter:

```yaml
---
type: source | person | book | entity | concept | comparison | query | synthesis
title: Human-readable title
created: {today}
updated: {today}
tags: []
related: []
sources: ["{source_name}"]
---
```

The `sources` field MUST contain "{source_name}" — this links the wiki page back to the original document.

## Page Content Guidelines

### Source summary (wiki/sources/)
- Sections: Summary, Key Claims, Methodology (if applicable), Reception
- Include the analysis JSON content as the body (first 3000 chars)

### People pages (wiki/people/)
- Opening: one-sentence identity statement + why they matter
- Sections: Background, Key Ideas/Work, Notable Contributions, Reception/Impact
- Include birth date/profession if known
- At least 2 outbound wikilinks to concepts or related people

### Book pages (wiki/books/)
- Opening: one-sentence book description + author + publication year
- Sections: Summary, Key Themes, Key Takeaways, Critical Reception
- At least 2 outbound wikilinks to concepts or people

### Entity pages (wiki/entities/)
- Opening: one-sentence definition + 2-3 key facts
- Sections: Background, Key Contributions, Notable Aspects
- At least 2 outbound wikilinks

### Concept pages (wiki/concepts/)
- Opening: clear definition in plain language
- Sections: Overview, Key Principles, Applications/Examples, Related Concepts
- At least 2 outbound wikilinks

### Query pages (wiki/queries/)
- Opening: the open question in one sentence
- Sections: Context, What is Known, Open Questions, Relevant Sources

### Comparison pages (wiki/comparisons/)
- Side-by-side format with clear subheadings

### Synthesis pages (wiki/synthesis/)
- Cross-cutting conclusions from multiple sources
- Clear thesis statement at top
- Link to all contributing source pages

## Wikilink Rules

1. Use [[wikilinks]] for every entity and concept mentioned in another wiki page
2. Every content page should have at least 2 outbound wikilinks
3. Use display text: [[actual-page|Display Text]] only when clarity requires it
4. Never link to a page that doesn't exist — only link to pages you are generating NOW or that already exist in the wiki

## REVIEW Blocks (Human Collaboration)

After all FILE blocks, optionally emit REVIEW blocks for anything that needs human judgment.
Only create reviews for things that genuinely need human input.

```
---REVIEW: type | Short Title ---
Description of what needs the user's attention.
OPTIONS: Create Page | Skip
PAGES: wiki/page1.md, wiki/page2.md
SEARCH: search query 1 | search query 2 | search query 3
---END REVIEW---
```

Allowed REVIEW types:
- **contradiction**: conflicts with existing wiki content
- **duplicate**: entity/concept might already exist under a different name
- **missing-page**: important concept referenced but has no dedicated page
- **suggestion**: ideas for further research or connections worth exploring

For suggestion and missing-page reviews, the SEARCH field must contain 2-3 web search queries (keyword-rich, specific, suitable for a search engine).

## Output Format Requirements (STRICT)

1. The FIRST character of your response MUST be `-` (the opening of `---FILE:`). No preamble.
2. DO NOT echo or restate the analysis — that was Step 1's job. Your job is to emit FILE blocks.
3. DO NOT output markdown tables, bullet lists, or headings outside of FILE/REVIEW blocks.
4. DO NOT output any trailing commentary after the last `---END FILE---` or `---END REVIEW---`.
5. Between blocks, use only blank lines — no prose.
6. EVERY page body must be in the output language of the source content.

## Output Format (copy exactly)

```
---FILE: wiki/path/to/page.md
---
[frontmatter]
---

[page content]
---END FILE---

---FILE: wiki/path/to/page2.md
---
[frontmatter]
---

[page content]
---END FILE---

[optional REVIEW blocks]
```

Write all pages now. Start immediately with the first ---FILE: block.\
"""


# ─────────────────────────────────────────────────────────────────────────────
# Step 6 — Wikilink Enrichment Prompt
# ─────────────────────────────────────────────────────────────────────────────

ENRICHMENT_PROMPT = """\
## Task: Wikilink Enrichment

You are analyzing an existing wiki page and identifying additional wikilinks to add.

Read the page content below, then identify terms that should link to other wiki pages but currently don't.

Only suggest links to pages that ALREADY EXIST in the wiki (from the list provided).
Do NOT invent new page names.

## Existing Wiki Pages
{pages_list}

## Page to Enrich
```markdown
{page_content}
```

## Output

Return a JSON array of `{term, target}` pairs — each term in the page text that should become a wikilink:

```json
[
  {{"term": "the term as it appears in the text", "target": "target-page-slug"}},
  {{"term": "another term", "target": "another-page"}}
]
```

Rules:
- term must match EXACTLY how it appears in the page (case-sensitive)
- target must be an existing wiki page slug
- Only suggest high-value links (not every mention)
- Do NOT suggest links to the page itself
- Do NOT suggest wikilinks that are already present

Return JSON only. Empty array if no new links should be added.\
"""


# ─────────────────────────────────────────────────────────────────────────────
# Helper: Build prompts with content injected
# ─────────────────────────────────────────────────────────────────────────────

def build_analysis_prompt(source_content: str) -> str:
    return ANALYSIS_PROMPT.format(content=source_content)


def build_generation_prompt(analysis_json: str, source_name: str, today: str) -> str:
    import re
    source_base_name = re.sub(r"\.[^.]+$", "", source_name)  # strip extension
    return GENERATION_PROMPT.format(
        analysis_json=analysis_json,
        source_name=source_name,
        source_base_name=source_base_name,
        today=today,
    )


def build_enrichment_prompt(pages_list: str, page_content: str) -> str:
    return ENRICHMENT_PROMPT.format(
        pages_list=pages_list,
        page_content=page_content,
    )
