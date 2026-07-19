# Sources & Markets Object Model — Design Spec

## Goal

`config/sources.py` (34 sources) and `config/markets.py` (4 markets) are both flat `list[dict]`, accessed everywhere via `.get("key", default)` / `["key"]` calls scattered through `src/collectors/base_collector.py`, all 27 collector implementations that read market fields, `src/orchestrator.py`, and `web_viewer.py`. No type safety, no autocomplete, no validation — a typo'd dict key silently returns `None`/the default instead of failing.

This is Phase 1 of a larger "apply OOP/architecture" effort the owner wants, deliberately scoped to just this: turn Sources and Markets into typed, validated objects, and migrate every consumer to use them. Later phases (not designed here) may cover collector-hierarchy patterns, a DSA-driven rework of keyword/skill matching (currently naive substring checks over 30+ keywords per job — a real Trie/Aho-Corasick candidate), and splitting up `web_viewer.py`.

Collectors are already properly object-oriented (`BaseCollector(ABC)` + 34 subclasses), and the job-data pipeline (`JobRaw` → `JobNormalized` → `SkillSignal` → `WeeklyMetric` in `src/storage/models.py`) is already clean, typed `@dataclass`es. This spec extends that same established pattern to the config layer — it is not introducing a new paradigm to the codebase.

## Non-goals

- Collector-hierarchy redesign (e.g. Strategy/Factory patterns for `_fetch_raw` implementations) — collectors stay exactly as they are, just typed on their `market` parameter.
- Any DSA-motivated algorithm change (keyword matching, deduplication, etc.) — explicitly deferred to a later phase.
- Splitting up `web_viewer.py` or any other unrelated architecture work.
- Runtime validation beyond the one new invariant below (no Pydantic-style coercion/parsing — these are Python object literals defined in source, not external untrusted input).
- Changing `ALLOWED_SOURCES`/`TARGET_MARKETS`/`SOURCES_BY_ID`/`ENABLED_SOURCES`'s names or list/dict shape — only what's inside them changes.

## Design

### New file: `config/models.py`

Four classes — the schema. `config/sources.py`/`config/markets.py` keep their current role as the actual *data*, instantiating these instead of writing dict literals.

```python
from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum


class SourceType(Enum):
    API = "API"
    HTML = "HTML"
    RSS = "RSS"
    GITHUB_LIST = "GITHUB_LIST"


@dataclass(frozen=True)
class GitHubRepoSpec:
    """One repo entry inside a GITHUB_LIST source's `repos` list."""
    repo_owner: str
    repo_name: str
    branch_candidates: list[str]
    paths: list[str]
    parser_mode: str = "auto"
    follow_md_links: bool = False
    max_linked_files: int = 10
    section_contains: list[str] | None = None
```

This exactly matches an existing internal `RepoSpec` dataclass already defined in `src/collectors/github_repo_collector.py` (confirmed unused anywhere else via `grep -rln "RepoSpec"`) - this spec's field list was corrected during implementation planning to match it field-for-field (adding `section_contains`, fixing `max_linked_files`'s default from `0` to `10`) rather than defining a second, slightly different shape. `github_repo_collector.py`'s local `RepoSpec` class and its `_parse_repo_spec()` dict-parsing method are removed entirely - `Source.repos` is now already typed at definition time, so no runtime parsing step is needed.

```python
@dataclass(frozen=True)
class Source:
    source_id: str
    display_name: str
    source_type: SourceType
    base_url: str
    rate_limit_per_minute: int
    robots_txt_allowed: bool
    requires_auth: bool
    tos_note: str
    enabled: bool = True
    disabled_reason: str | None = None
    repos: list[GitHubRepoSpec] | None = None

    def __post_init__(self) -> None:
        # sources.py's own module docstring states this as a hard
        # requirement ("tos_note must be populated before a source is
        # registered") but nothing previously enforced it - a source
        # could be added with tos_note="" and nothing would catch it.
        if not self.tos_note or not self.tos_note.strip():
            raise ValueError(
                f"Source '{self.source_id}': tos_note must be non-empty "
                "before a source is registered."
            )


@dataclass(frozen=True)
class Market:
    market_id: str
    display_name: str
    keywords: list[str]
    crawl_keywords: list[str]
    countries: list[str]
    remote_filter: bool
    experience_levels: list[str]
    salary_required: bool
    max_jobs_per_source: int
    source_overrides: dict[str, int] = field(default_factory=dict)
    source_allowlist: list[str] | None = None

    def effective_cap_for(self, source_id: str) -> int:
        """The actual per-run job cap for a given source in this market -
        the market default, or a source-specific override if lower.
        Consolidates logic that currently lives inline in
        BaseCollector.collect()."""
        override = self.source_overrides.get(source_id)
        if override is not None:
            return min(override, self.max_jobs_per_source)
        return self.max_jobs_per_source

    def allows_source(self, source_id: str) -> bool:
        """Consolidates the source_allowlist check that currently lives
        inline in orchestrator.py's run_ingestion()."""
        return self.source_allowlist is None or source_id in self.source_allowlist
```

`source_overrides` simplifies from the current `{"himalayas": {"max_jobs": 50}}` (a dict of dicts, only ever containing one key) to `{"himalayas": 50}` (a flat `dict[str, int]`) — the extra nesting level in the original never carried any information beyond the single `max_jobs` value.

### `config/sources.py` and `config/markets.py`

Each dict literal becomes a constructor call with identical field values - a mechanical transformation, not a data change:

```python
# Before
{
    "source_id": "remotive",
    "display_name": "Remotive",
    "source_type": "API",
    ...
}

# After
Source(
    source_id="remotive",
    display_name="Remotive",
    source_type=SourceType.API,
    ...
)
```

`SOURCES_BY_ID`/`ENABLED_SOURCES`/`TARGET_MARKETS` keep their exact current construction (`{s.source_id: s for s in ALLOWED_SOURCES}` etc.) - only the element type changes from `dict` to `Source`/`Market`.

The two real `source_overrides` occurrences in `config/markets.py` reshape along with everything else: `ai_ml_global`'s `{"adzuna": {"max_jobs": 150}, "himalayas": {"max_jobs": 50}}` becomes `{"adzuna": 150, "himalayas": 50}`; `swe_backend_global`'s `{"himalayas": {"max_jobs": 50}}` becomes `{"himalayas": 50}` - matching `Market.source_overrides`'s simplified `dict[str, int]` shape above, not the original nested-dict shape.

### Consumer migration

- **`src/collectors/base_collector.py`**: `self._source_cfg = SOURCES_BY_ID.get(...)` (dict) → `self._source: Source | None = SOURCES_BY_ID.get(...)`. `collect(self, market: dict)` → `collect(self, market: Market)`. The current dict-copy override trick:
  ```python
  market = {**market, "max_jobs_per_source": effective_cap}
  ```
  becomes:
  ```python
  effective_cap = market.effective_cap_for(self.source_id)
  if effective_cap != market.max_jobs_per_source:
      market = replace(market, max_jobs_per_source=effective_cap)
  ```
  using `dataclasses.replace()` since `Market` is frozen.

- **All 27 collectors reading market fields** (`src/collectors/*.py`, 69 call sites total, confirmed by direct grep): `_fetch_raw(self, market: dict)` → `_fetch_raw(self, market: Market)`; `market.get("keywords", [])` → `market.keywords`; `market["market_id"]` → `market.market_id`; `market.get("max_jobs_per_source", N)` → `market.max_jobs_per_source`; etc. Mechanical per-file edits - the same handful of field-access patterns repeat across files (confirmed by sampling `remotive_collector.py`, `arbeitnow_collector.py`, `pakistanjobsbank_collector.py`, `himalayas_collector.py`).

- **`src/collectors/github_repo_collector.py`**: reads `self._source.repos` (`list[GitHubRepoSpec] | None`) instead of a dict-based repos list; each repo's fields via attribute access (`repo.repo_owner` instead of `repo["repo_owner"]`, etc.).

- **`src/orchestrator.py`**: `SOURCES_BY_ID[source_id].get("enabled", False)` → `SOURCES_BY_ID[source_id].enabled`. The inline allowlist check in `run_ingestion()`:
  ```python
  if source_allowlist is not None and collector.source_id not in source_allowlist:
      continue
  ```
  becomes:
  ```python
  if not market.allows_source(collector.source_id):
      continue
  ```
  `run_ingestion(market: dict, ...)` and other market-typed signatures in this file become `market: Market`.

- **`web_viewer.py`**: the one lookup site,
  ```python
  market_display_names = {m["market_id"]: m["display_name"] for m in TARGET_MARKETS}
  ```
  becomes
  ```python
  market_display_names = {m.market_id: m.display_name for m in TARGET_MARKETS}
  ```

## Definition of done

`config/models.py` exists with `SourceType`, `Source`, `GitHubRepoSpec`, `Market`. `config/sources.py`/`config/markets.py` construct instances of these instead of dict literals, with identical data. Every consumer (`base_collector.py`, all 27 collectors, `orchestrator.py`, `github_repo_collector.py`, `web_viewer.py`) uses attribute access, not dict access. A source with an empty `tos_note` fails construction. `Market.effective_cap_for()`/`allows_source()` replace the equivalent inline logic in `base_collector.py`/`orchestrator.py`. Full test suite passes (`ALLOWED_SOURCES`/`TARGET_MARKETS`'s shape is otherwise unchanged, so behavior - which sources run, what they collect, what gets capped - is identical to before this spec).
