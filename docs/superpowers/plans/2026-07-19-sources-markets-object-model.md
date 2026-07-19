# Sources & Markets Object Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace `config/sources.py`'s and `config/markets.py`'s flat `list[dict]` configuration with typed, validated `Source`/`Market` dataclasses, and migrate every consumer (base_collector.py, all 27 collector files, orchestrator.py, web_viewer.py) from dict access to attribute access.

**Architecture:** A new `config/models.py` defines the schema (`SourceType` enum, `Source`/`GitHubRepoSpec`/`Market` frozen dataclasses). `config/sources.py`/`config/markets.py` keep their exact current names/shapes (`ALLOWED_SOURCES`, `TARGET_MARKETS`, `SOURCES_BY_ID`, `ENABLED_SOURCES`) but construct typed objects instead of dict literals — a data-preserving transformation. Every consumer then swaps dict-style access (`.get("field", default)` / `["field"]`) for attribute access (`.field`), which is mechanical once the schema exists.

**Tech Stack:** Python `dataclasses` (already the established pattern for `src/storage/models.py`'s `JobRaw`/`JobNormalized`/etc.) - no new dependencies.

## Global Constraints

- Never write "Co-Authored-By: Claude" into any commit in this repo.
- Every pytest invocation must use `--basetemp=C:/Users/moham/AppData/Local/Temp/claude/d--vs-code-Job-Market-Intelligence/a7f807f9-3c99-49f5-9532-b27cedca2513/scratchpad/pytest-basetemp`.
- This is a Windows dev environment. Nothing in this plan touches `fcntl`-based locking - not relevant here.
- `ALLOWED_SOURCES`/`TARGET_MARKETS`/`SOURCES_BY_ID`/`ENABLED_SOURCES` keep their exact current names and list/dict shapes - only the element type changes from `dict` to `Source`/`Market`. Do not rename these.
- Every data-preserving conversion (Tasks 2, 3) must produce byte-for-byte identical field *values* to the current dicts - this is a syntax change, not a data change. `source_overrides` is the one deliberate shape change (nested `{"x": {"max_jobs": N}}` → flat `{"x": N}` per the spec), not a value change.
- This plan does not touch web-facing UI/templates - no browser verification needed. Final verification is the automated suite plus a plain `python -c "import src.orchestrator"` sanity check (the single point where every `Source`/`Market` gets instantiated and every collector gets constructed).

---

### Task 1: `config/models.py` - the schema

**Files:**
- Create: `config/models.py`
- Test: `tests/test_config_models.py`

**Interfaces:**
- Produces: `SourceType` (Enum: `API`, `HTML`, `RSS`, `GITHUB_LIST`), `GitHubRepoSpec` (frozen dataclass), `Source` (frozen dataclass, raises `ValueError` in `__post_init__` if `tos_note` is empty/whitespace-only), `Market` (frozen dataclass with `effective_cap_for(source_id: str) -> int` and `allows_source(source_id: str) -> bool` methods). All four are imported by every later task in this plan.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_config_models.py`:

```python
"""
tests/test_config_models.py
─────────────────────────────
Regression coverage for config/models.py - see
docs/superpowers/specs/2026-07-19-sources-markets-object-model-design.md.
"""
import pytest

from config.models import GitHubRepoSpec, Market, Source, SourceType


def _make_source(**overrides):
    defaults = dict(
        source_id="testsource",
        display_name="Test Source",
        source_type=SourceType.API,
        base_url="https://example.com/api",
        rate_limit_per_minute=30,
        robots_txt_allowed=True,
        requires_auth=False,
        tos_note="Public API, no restriction.",
        enabled=True,
    )
    defaults.update(overrides)
    return Source(**defaults)


def _make_market(**overrides):
    defaults = dict(
        market_id="test_market",
        display_name="Test Market",
        keywords=["python"],
        crawl_keywords=["python"],
        countries=["United States"],
        remote_filter=False,
        experience_levels=["mid"],
        salary_required=False,
        max_jobs_per_source=500,
    )
    defaults.update(overrides)
    return Market(**defaults)


class TestSourceType:
    def test_four_members(self):
        assert {m.value for m in SourceType} == {"API", "HTML", "RSS", "GITHUB_LIST"}


class TestSource:
    def test_constructs_with_required_fields(self):
        s = _make_source()
        assert s.source_id == "testsource"
        assert s.source_type == SourceType.API
        assert s.enabled is True
        assert s.disabled_reason is None
        assert s.repos is None

    def test_is_frozen(self):
        s = _make_source()
        with pytest.raises(AttributeError):
            s.enabled = False

    def test_empty_tos_note_raises(self):
        with pytest.raises(ValueError, match="tos_note"):
            _make_source(tos_note="")

    def test_whitespace_only_tos_note_raises(self):
        with pytest.raises(ValueError, match="tos_note"):
            _make_source(tos_note="   ")

    def test_disabled_source_with_reason(self):
        s = _make_source(enabled=False, disabled_reason="Quota exhausted.")
        assert s.enabled is False
        assert s.disabled_reason == "Quota exhausted."

    def test_github_list_source_with_repos(self):
        repo = GitHubRepoSpec(
            repo_owner="octocat",
            repo_name="Hello-World",
            branch_candidates=["main"],
            paths=["README.md"],
        )
        s = _make_source(source_type=SourceType.GITHUB_LIST, repos=[repo])
        assert s.repos == [repo]
        assert s.repos[0].repo_owner == "octocat"


class TestGitHubRepoSpec:
    def test_defaults(self):
        spec = GitHubRepoSpec(
            repo_owner="octocat",
            repo_name="Hello-World",
            branch_candidates=["main"],
            paths=["README.md"],
        )
        assert spec.parser_mode == "auto"
        assert spec.follow_md_links is False
        assert spec.max_linked_files == 10
        assert spec.section_contains is None

    def test_is_frozen(self):
        spec = GitHubRepoSpec(
            repo_owner="octocat", repo_name="Hello-World",
            branch_candidates=["main"], paths=["README.md"],
        )
        with pytest.raises(AttributeError):
            spec.parser_mode = "html_table"


class TestMarket:
    def test_constructs_with_required_fields(self):
        m = _make_market()
        assert m.market_id == "test_market"
        assert m.source_overrides == {}
        assert m.source_allowlist is None

    def test_is_frozen(self):
        m = _make_market()
        with pytest.raises(AttributeError):
            m.max_jobs_per_source = 999

    def test_effective_cap_for_no_override_returns_market_default(self):
        m = _make_market(max_jobs_per_source=500)
        assert m.effective_cap_for("anysource") == 500

    def test_effective_cap_for_with_override_returns_lower_value(self):
        m = _make_market(max_jobs_per_source=500, source_overrides={"himalayas": 50})
        assert m.effective_cap_for("himalayas") == 50
        assert m.effective_cap_for("othersource") == 500

    def test_effective_cap_for_override_never_exceeds_market_default(self):
        # An override higher than the market default is clamped down -
        # "only ever lowers the global cap", matching the current
        # config/markets.py comment this behavior is carried over from.
        m = _make_market(max_jobs_per_source=100, source_overrides={"x": 9999})
        assert m.effective_cap_for("x") == 100

    def test_allows_source_with_no_allowlist_allows_everything(self):
        m = _make_market(source_allowlist=None)
        assert m.allows_source("anything") is True

    def test_allows_source_with_allowlist_restricts(self):
        m = _make_market(source_allowlist=["devsinc", "pmcl"])
        assert m.allows_source("devsinc") is True
        assert m.allows_source("himalayas") is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_config_models.py -v --basetemp=C:/Users/moham/AppData/Local/Temp/claude/d--vs-code-Job-Market-Intelligence/a7f807f9-3c99-49f5-9532-b27cedca2513/scratchpad/pytest-basetemp`
Expected: FAIL - `ModuleNotFoundError: No module named 'config.models'`

- [ ] **Step 3: Create `config/models.py`**

```python
"""
config/models.py
─────────────────
Typed schema for the data + collection config layer: what a "source" and
a "market" are. config/sources.py and config/markets.py hold the actual
data (instances of these classes); this file holds only the shape.

See docs/superpowers/specs/2026-07-19-sources-markets-object-model-design.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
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
        # This module's own docstring convention (previously only a
        # comment in config/sources.py) states tos_note must be
        # populated before a source is registered - nothing previously
        # enforced it.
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
        Never raises the market default, only lowers it."""
        override = self.source_overrides.get(source_id)
        if override is not None:
            return min(override, self.max_jobs_per_source)
        return self.max_jobs_per_source

    def allows_source(self, source_id: str) -> bool:
        return self.source_allowlist is None or source_id in self.source_allowlist
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_config_models.py -v --basetemp=C:/Users/moham/AppData/Local/Temp/claude/d--vs-code-Job-Market-Intelligence/a7f807f9-3c99-49f5-9532-b27cedca2513/scratchpad/pytest-basetemp`
Expected: PASS (18 tests)

- [ ] **Step 5: Commit**

```bash
git add config/models.py tests/test_config_models.py
git commit -m "feat: add Source/Market typed config schema (config/models.py)"
```

---

### Task 2: Migrate `config/sources.py` to construct `Source` objects

**Files:**
- Modify: `config/sources.py` (complete rewrite of the 34 dict literals into `Source(...)` calls - field values unchanged)

**Interfaces:**
- Consumes: `Source`, `SourceType`, `GitHubRepoSpec` from `config/models.py` (Task 1).
- Produces: `ALLOWED_SOURCES: list[Source]`, `SOURCES_BY_ID: dict[str, Source]`, `ENABLED_SOURCES: list[Source]` - same names/shapes as before, element type changed.

- [ ] **Step 1: Add the import and convert every source dict to a `Source(...)` call**

At the top of `config/sources.py`, add right after the module docstring:

```python
from config.models import GitHubRepoSpec, Source, SourceType
```

Then convert every entry in `ALLOWED_SOURCES` from a dict literal to a `Source(...)` call. The transformation is purely mechanical - identical field values, `source_type` strings become `SourceType` members, dict keys become keyword arguments. Four fully-worked examples below cover every shape that occurs in the file; apply the same transformation to all remaining entries, preserving their exact current order and field values.

**Example 1 - simple enabled API source** (`remotive`, first entry):

```python
# Before:
{
    "source_id": "remotive",
    "display_name": "Remotive",
    "source_type": "API",
    "base_url": "https://remotive.com/api/remote-jobs",
    "rate_limit_per_minute": 20,
    "robots_txt_allowed": True,
    "requires_auth": False,
    "tos_note": (
        "Public REST API. No ToS restriction on reasonable automated access. "
        "Remotive encourages developer use of their API."
    ),
    "enabled": True,
},

# After:
Source(
    source_id="remotive",
    display_name="Remotive",
    source_type=SourceType.API,
    base_url="https://remotive.com/api/remote-jobs",
    rate_limit_per_minute=20,
    robots_txt_allowed=True,
    requires_auth=False,
    tos_note=(
        "Public REST API. No ToS restriction on reasonable automated access. "
        "Remotive encourages developer use of their API."
    ),
    enabled=True,
),
```

**Example 2 - disabled source with `disabled_reason`** (`jsearch`):

```python
# Before:
{
    "source_id": "jsearch",
    "display_name": "JSearch (RapidAPI)",
    "source_type": "API",
    "base_url": "https://jsearch.p.rapidapi.com",
    "rate_limit_per_minute": 30,
    "robots_txt_allowed": True,
    "requires_auth": True,                   # JSEARCH_API_KEY required in .env
    "tos_note": (
        "RapidAPI subscriber terms apply. JSearch aggregates publicly "
        "listed jobs from Indeed, LinkedIn, Glassdoor, and others. "
        "No direct scraping — API access only."
    ),
    "enabled": False,
    "disabled_reason": "Quota-sensitive paid API; enable explicitly when quota is available.",
},

# After:
Source(
    source_id="jsearch",
    display_name="JSearch (RapidAPI)",
    source_type=SourceType.API,
    base_url="https://jsearch.p.rapidapi.com",
    rate_limit_per_minute=30,
    robots_txt_allowed=True,
    requires_auth=True,                   # JSEARCH_API_KEY required in .env
    tos_note=(
        "RapidAPI subscriber terms apply. JSearch aggregates publicly "
        "listed jobs from Indeed, LinkedIn, Glassdoor, and others. "
        "No direct scraping — API access only."
    ),
    enabled=False,
    disabled_reason="Quota-sensitive paid API; enable explicitly when quota is available.",
),
```

**Example 3 - RSS source** (`himalayas_rss`) and **HTML source** (`findwork_crawl`) - same pattern, `source_type=SourceType.RSS` / `source_type=SourceType.HTML` respectively; no other differences from Example 1's shape.

**Example 4 - GITHUB_LIST source with `repos`** (`github_simplify_2026`):

```python
# Before:
{
    "source_id": "github_simplify_2026",
    "display_name": "GitHub: Simplify Summer 2026 Internships",
    "source_type": "GITHUB_LIST",
    "base_url": "https://raw.githubusercontent.com",
    "rate_limit_per_minute": 60,
    "robots_txt_allowed": True,
    "requires_auth": False,
    "tos_note": "Public GitHub repo README lists internships. Pulled via raw.githubusercontent.com for research/analytics.",
    "enabled": True,
    "repos": [
        {
            "repo_owner": "SimplifyJobs",
            "repo_name": "Summer2026-Internships",
            "branch_candidates": ["dev", "main", "master"],
            "paths": ["README.md"],
            "parser_mode": "auto",
        }
    ],
},

# After:
Source(
    source_id="github_simplify_2026",
    display_name="GitHub: Simplify Summer 2026 Internships",
    source_type=SourceType.GITHUB_LIST,
    base_url="https://raw.githubusercontent.com",
    rate_limit_per_minute=60,
    robots_txt_allowed=True,
    requires_auth=False,
    tos_note="Public GitHub repo README lists internships. Pulled via raw.githubusercontent.com for research/analytics.",
    enabled=True,
    repos=[
        GitHubRepoSpec(
            repo_owner="SimplifyJobs",
            repo_name="Summer2026-Internships",
            branch_candidates=["dev", "main", "master"],
            paths=["README.md"],
            parser_mode="auto",
        )
    ],
),
```

Apply Example 4's pattern to all six `GITHUB_LIST` sources (`github_simplify_2026`, `github_vansh_2026`, `github_speedyapply_2026` - has 2 repo entries, `github_jobright_2026` - has 6 repo entries, `github_nuft_quant_2026`, `github_offseason_internships`) - each repo dict in their `repos` list becomes a `GitHubRepoSpec(...)` call with identical field values, preserving whichever of `parser_mode`/`follow_md_links`/`max_linked_files` each entry currently sets explicitly (fields not set explicitly keep `GitHubRepoSpec`'s defaults from Task 1: `parser_mode="auto"`, `follow_md_links=False`, `max_linked_files=10`).

Change the list's own type annotation:

```python
# Before:
ALLOWED_SOURCES: list[dict] = [

# After:
ALLOWED_SOURCES: list[Source] = [
```

- [ ] **Step 2: Update the lookup helpers' type annotations**

At the bottom of the file:

```python
# Before:
SOURCES_BY_ID: dict[str, dict] = {s["source_id"]: s for s in ALLOWED_SOURCES}
ENABLED_SOURCES: list[dict] = [s for s in ALLOWED_SOURCES if s.get("enabled", True)]

# After:
SOURCES_BY_ID: dict[str, Source] = {s.source_id: s for s in ALLOWED_SOURCES}
ENABLED_SOURCES: list[Source] = [s for s in ALLOWED_SOURCES if s.enabled]
```

- [ ] **Step 3: Write a data-preservation test**

Create `tests/test_sources_config_data_preserved.py`:

```python
"""
tests/test_sources_config_data_preserved.py
───────────────────────────────────────────────
Confirms config/sources.py's migration from dict literals to Source(...)
objects (2026-07-19) didn't silently drop or alter any source - see
docs/superpowers/specs/2026-07-19-sources-markets-object-model-design.md.
"""
from config.models import Source, SourceType
from config.sources import ALLOWED_SOURCES, ENABLED_SOURCES, SOURCES_BY_ID


def test_all_sources_are_source_instances():
    assert len(ALLOWED_SOURCES) == 34
    assert all(isinstance(s, Source) for s in ALLOWED_SOURCES)


def test_source_ids_are_unique_and_match_sources_by_id():
    ids = [s.source_id for s in ALLOWED_SOURCES]
    assert len(ids) == len(set(ids)), "duplicate source_id found"
    assert SOURCES_BY_ID == {s.source_id: s for s in ALLOWED_SOURCES}


def test_enabled_sources_matches_enabled_flag():
    assert ENABLED_SOURCES == [s for s in ALLOWED_SOURCES if s.enabled]
    assert all(s.enabled for s in ENABLED_SOURCES)


def test_spot_check_known_values_unchanged():
    remotive = SOURCES_BY_ID["remotive"]
    assert remotive.display_name == "Remotive"
    assert remotive.source_type == SourceType.API
    assert remotive.rate_limit_per_minute == 20
    assert remotive.enabled is True

    jsearch = SOURCES_BY_ID["jsearch"]
    assert jsearch.enabled is False
    assert jsearch.disabled_reason == "Quota-sensitive paid API; enable explicitly when quota is available."

    himalayas = SOURCES_BY_ID["himalayas"]
    assert himalayas.source_type == SourceType.API
    assert himalayas.enabled is True


def test_github_list_sources_have_typed_repos():
    simplify = SOURCES_BY_ID["github_simplify_2026"]
    assert simplify.source_type == SourceType.GITHUB_LIST
    assert simplify.repos is not None
    assert len(simplify.repos) == 1
    assert simplify.repos[0].repo_owner == "SimplifyJobs"
    assert simplify.repos[0].repo_name == "Summer2026-Internships"

    jobright = SOURCES_BY_ID["github_jobright_2026"]
    assert len(jobright.repos) == 6


def test_non_github_sources_have_no_repos():
    assert SOURCES_BY_ID["remotive"].repos is None
```

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_sources_config_data_preserved.py -v --basetemp=C:/Users/moham/AppData/Local/Temp/claude/d--vs-code-Job-Market-Intelligence/a7f807f9-3c99-49f5-9532-b27cedca2513/scratchpad/pytest-basetemp`
Expected: PASS (6 tests). If any source's `tos_note` was accidentally left empty during the conversion, this step will instead fail at import time with the `ValueError` from `Source.__post_init__` - fix the offending entry and re-run.

- [ ] **Step 5: Commit**

```bash
git add config/sources.py tests/test_sources_config_data_preserved.py
git commit -m "feat: migrate config/sources.py to construct Source objects"
```

---

### Task 3: Migrate `config/markets.py` to construct `Market` objects

**Files:**
- Modify: `config/markets.py` (complete rewrite of the 4 dict literals into `Market(...)` calls)

**Interfaces:**
- Consumes: `Market` from `config/models.py` (Task 1).
- Produces: `TARGET_MARKETS: list[Market]` - same name/shape as before, element type changed.

- [ ] **Step 1: Add the import**

At the top of `config/markets.py`, after the module docstring:

```python
from config.models import Market
```

- [ ] **Step 2: Convert all 4 market dicts to `Market(...)` calls**

```python
# Before:
TARGET_MARKETS: list[dict] = [
    {
        "market_id": "ai_ml_global",
        "display_name": "AI & Machine Learning (Global)",
        "keywords": [ ... 30 entries unchanged ... ],
        "crawl_keywords": [ ... 20 entries unchanged ... ],
        "countries": ["United States", "United Kingdom", "Germany", "Canada"],
        "remote_filter": False,
        "experience_levels": ["entry", "mid", "senior"],
        "salary_required": False,
        "max_jobs_per_source": 500,
        "source_overrides": {
            "adzuna": {"max_jobs": 150},
            "himalayas": {"max_jobs": 50},
        },
    },
    ...

# After:
TARGET_MARKETS: list[Market] = [
    Market(
        market_id="ai_ml_global",
        display_name="AI & Machine Learning (Global)",
        keywords=[ ... same 30 entries, unchanged ... ],
        crawl_keywords=[ ... same 20 entries, unchanged ... ],
        countries=["United States", "United Kingdom", "Germany", "Canada"],
        remote_filter=False,
        experience_levels=["entry", "mid", "senior"],
        salary_required=False,
        max_jobs_per_source=500,
        source_overrides={
            "adzuna": 150,
            "himalayas": 50,
        },
    ),
    ...
```

Apply the identical mechanical transformation (dict → `Market(...)`, `key: value` → `key=value`) to the remaining 3 markets (`swe_backend_global`, `pakistan_jobs_all`, `pakistan_company_boards`), preserving every field's exact current value. Two shape changes to apply consistently:

1. **`source_overrides` reshapes** from nested `{"x": {"max_jobs": N}}` to flat `{"x": N}` - the only two occurrences are `ai_ml_global` (`adzuna` → `150`, `himalayas` → `50`, shown above) and `swe_backend_global` (`himalayas` → `50`). `pakistan_jobs_all` and `pakistan_company_boards` have no `source_overrides` key currently - leave the `Market(...)` call for those two without a `source_overrides=` argument at all (the dataclass default `field(default_factory=dict)` from Task 1 supplies `{}`, identical to today's implicit absence).
2. **`source_allowlist`** carries over unchanged as a plain `key=value` (already a flat list, e.g. `source_allowlist=["pakistanjobsbank"]` for `pakistan_jobs_all`, and the 14-source list for `pakistan_company_boards`). `ai_ml_global`/`swe_backend_global` have no `source_allowlist` key currently - leave their `Market(...)` calls without a `source_allowlist=` argument (defaults to `None` per Task 1).

Leave the commented-out `devops_remote` future-market template exactly as-is (still a commented-out dict literal, not migrated - it's inert either way and this plan makes no behavior change to it).

- [ ] **Step 3: Write a data-preservation test**

Create `tests/test_markets_config_data_preserved.py`:

```python
"""
tests/test_markets_config_data_preserved.py
───────────────────────────────────────────────
Confirms config/markets.py's migration from dict literals to Market(...)
objects (2026-07-19) didn't silently drop or alter any market - see
docs/superpowers/specs/2026-07-19-sources-markets-object-model-design.md.
"""
from config.models import Market
from config.markets import TARGET_MARKETS


def test_all_markets_are_market_instances():
    assert len(TARGET_MARKETS) == 4
    assert all(isinstance(m, Market) for m in TARGET_MARKETS)


def test_market_ids_are_unique():
    ids = [m.market_id for m in TARGET_MARKETS]
    assert len(ids) == len(set(ids))
    assert set(ids) == {
        "ai_ml_global", "swe_backend_global",
        "pakistan_jobs_all", "pakistan_company_boards",
    }


def _by_id(market_id):
    return next(m for m in TARGET_MARKETS if m.market_id == market_id)


def test_ai_ml_global_source_overrides_reshaped_correctly():
    m = _by_id("ai_ml_global")
    assert m.source_overrides == {"adzuna": 150, "himalayas": 50}
    assert m.effective_cap_for("himalayas") == 50
    assert m.effective_cap_for("adzuna") == 150
    assert m.effective_cap_for("remotive") == 500  # no override -> market default


def test_swe_backend_global_source_overrides_reshaped_correctly():
    m = _by_id("swe_backend_global")
    assert m.source_overrides == {"himalayas": 50}


def test_markets_without_overrides_default_to_empty_dict():
    assert _by_id("pakistan_jobs_all").source_overrides == {}
    assert _by_id("pakistan_company_boards").source_overrides == {}


def test_pakistan_jobs_all_source_allowlist_unchanged():
    m = _by_id("pakistan_jobs_all")
    assert m.source_allowlist == ["pakistanjobsbank"]
    assert m.allows_source("pakistanjobsbank") is True
    assert m.allows_source("remotive") is False


def test_pakistan_company_boards_source_allowlist_unchanged():
    m = _by_id("pakistan_company_boards")
    assert m.source_allowlist == [
        "devsinc", "pmcl", "vyro", "kodifly", "veeam", "motive",
        "spglobal", "contour", "venturedive", "carbonteq",
        "softwarefinder", "dpl", "xgrid", "tenpearls",
    ]


def test_global_markets_have_no_allowlist():
    assert _by_id("ai_ml_global").source_allowlist is None
    assert _by_id("swe_backend_global").source_allowlist is None
    assert _by_id("ai_ml_global").allows_source("anysource") is True


def test_pakistan_jobs_all_max_jobs_per_source_unbounded():
    assert _by_id("pakistan_jobs_all").max_jobs_per_source == 1_000_000
```

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_markets_config_data_preserved.py -v --basetemp=C:/Users/moham/AppData/Local/Temp/claude/d--vs-code-Job-Market-Intelligence/a7f807f9-3c99-49f5-9532-b27cedca2513/scratchpad/pytest-basetemp`
Expected: PASS (9 tests)

- [ ] **Step 5: Commit**

```bash
git add config/markets.py tests/test_markets_config_data_preserved.py
git commit -m "feat: migrate config/markets.py to construct Market objects"
```

---

### Task 4: Migrate `src/collectors/base_collector.py`

**Files:**
- Modify: `src/collectors/base_collector.py` (full current content is 142 lines; changes below cover `__init__` and `collect()`)
- Test: `tests/test_base_collector_market_object.py`

**Interfaces:**
- Consumes: `Source`, `Market` from `config/models.py` (Task 1); `SOURCES_BY_ID: dict[str, Source]` from `config/sources.py` (Task 2).
- Produces: `BaseCollector.collect(self, market: Market) -> list[JobRaw]` (signature change from `market: dict`); `BaseCollector._source: Source | None` (renamed from `self._source_cfg`, now typed) - later tasks' collectors read `self._source` where they previously read `self._source_cfg`.

- [ ] **Step 1: Update imports and `__init__`**

```python
# Before:
from config.sources import SOURCES_BY_ID
from src.storage.models import JobRaw

class BaseCollector(ABC):
    source_id: str = ""   # override in subclass

    def __init__(self) -> None:
        self._source_cfg = SOURCES_BY_ID.get(self.source_id)
        if not self._source_cfg:
            raise ValueError(
                f"Collector source_id '{self.source_id}' is not in ALLOWED_SOURCES. "
                "Register it in config/sources.py before use."
            )
        if not self._source_cfg.get("enabled", True):
            raise ValueError(f"Source '{self.source_id}' is disabled in ALLOWED_SOURCES.")

        rpm = self._source_cfg.get("rate_limit_per_minute") or 60
        self._rate_limit_delay = 60.0 / rpm
        self._last_request_at: float = 0.0

# After:
from config.models import Market, Source
from config.sources import SOURCES_BY_ID
from src.storage.models import JobRaw

class BaseCollector(ABC):
    source_id: str = ""   # override in subclass

    def __init__(self) -> None:
        self._source: Source | None = SOURCES_BY_ID.get(self.source_id)
        if not self._source:
            raise ValueError(
                f"Collector source_id '{self.source_id}' is not in ALLOWED_SOURCES. "
                "Register it in config/sources.py before use."
            )
        if not self._source.enabled:
            raise ValueError(f"Source '{self.source_id}' is disabled in ALLOWED_SOURCES.")

        rpm = self._source.rate_limit_per_minute or 60
        self._rate_limit_delay = 60.0 / rpm
        self._last_request_at: float = 0.0
```

- [ ] **Step 2: Update `collect()`**

```python
# Before:
    def collect(self, market: dict) -> list[JobRaw]:
        """
        Run collection for one market. Never raises.
        Returns empty list if the source is blocked or errors occur.
        """
        # Compliance gate: robots.txt
        if not self._source_cfg.get("robots_txt_allowed", False):
            logger.warning(
                "[%s] robots.txt disallows automated access — skipping.",
                self.source_id,
            )
            return []

        try:
            # Apply per-source cap override (only ever lowers the global cap)
            override = (
                market.get("source_overrides", {})
                .get(self.source_id, {})
            )
            if override.get("max_jobs") is not None:
                effective_cap = min(
                    override["max_jobs"],
                    market.get("max_jobs_per_source", override["max_jobs"]),
                )
                if effective_cap != market.get("max_jobs_per_source"):
                    logger.debug(
                        "[%s] source_overrides: capping max_jobs_per_source "
                        "%d → %d for market '%s'",
                        self.source_id,
                        market.get("max_jobs_per_source"),
                        effective_cap,
                        market["market_id"],
                    )
                    market = {**market, "max_jobs_per_source": effective_cap}

            results = self._fetch_raw(market)
            logger.info(
                "[%s] Collected %d raw jobs for market '%s'.",
                self.source_id, len(results), market["market_id"],
            )
            return results
        except RetryError as exc:
            logger.error(
                "[%s] All retries exhausted for market '%s': %s",
                self.source_id, market["market_id"], exc,
            )
            return []
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "[%s] Unexpected error for market '%s': %s",
                self.source_id, market["market_id"], exc, exc_info=True,
            )
            return []

# After:
    def collect(self, market: Market) -> list[JobRaw]:
        """
        Run collection for one market. Never raises.
        Returns empty list if the source is blocked or errors occur.
        """
        # Compliance gate: robots.txt
        if not self._source.robots_txt_allowed:
            logger.warning(
                "[%s] robots.txt disallows automated access — skipping.",
                self.source_id,
            )
            return []

        try:
            # Apply per-source cap override (only ever lowers the global cap)
            effective_cap = market.effective_cap_for(self.source_id)
            if effective_cap != market.max_jobs_per_source:
                logger.debug(
                    "[%s] source_overrides: capping max_jobs_per_source "
                    "%d → %d for market '%s'",
                    self.source_id,
                    market.max_jobs_per_source,
                    effective_cap,
                    market.market_id,
                )
                market = replace(market, max_jobs_per_source=effective_cap)

            results = self._fetch_raw(market)
            logger.info(
                "[%s] Collected %d raw jobs for market '%s'.",
                self.source_id, len(results), market.market_id,
            )
            return results
        except RetryError as exc:
            logger.error(
                "[%s] All retries exhausted for market '%s': %s",
                self.source_id, market.market_id, exc,
            )
            return []
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "[%s] Unexpected error for market '%s': %s",
                self.source_id, market.market_id, exc, exc_info=True,
            )
            return []
```

Add `replace` to the `dataclasses` import at the top of the file (there is no existing `dataclasses` import in this file - add a new line):

```python
from dataclasses import replace
```

- [ ] **Step 3: Update the abstract method signature and docstring**

```python
# Before:
    @abstractmethod
    def _fetch_raw(self, market: dict) -> list[JobRaw]:
        """
        Must be implemented by each concrete collector.
        May raise — exceptions are caught by collect().
        """

# After:
    @abstractmethod
    def _fetch_raw(self, market: Market) -> list[JobRaw]:
        """
        Must be implemented by each concrete collector.
        May raise — exceptions are caught by collect().
        """
```

- [ ] **Step 4: Write the failing tests**

Create `tests/test_base_collector_market_object.py`:

```python
"""
tests/test_base_collector_market_object.py
───────────────────────────────────────────────
Regression coverage for BaseCollector's migration to typed Source/Market
objects (2026-07-19) - see
docs/superpowers/specs/2026-07-19-sources-markets-object-model-design.md.
"""
import pytest

from config.models import Market, Source, SourceType
from src.collectors.base_collector import BaseCollector
from src.storage.models import JobRaw


def _make_market(**overrides):
    defaults = dict(
        market_id="test_market", display_name="Test Market",
        keywords=[], crawl_keywords=[], countries=["Global"],
        remote_filter=False, experience_levels=["mid"],
        salary_required=False, max_jobs_per_source=500,
    )
    defaults.update(overrides)
    return Market(**defaults)


class _FakeCollector(BaseCollector):
    source_id = "faketest"

    def __init__(self):
        self.fetch_raw_called_with = None
        super().__init__()

    def _fetch_raw(self, market):
        self.fetch_raw_called_with = market
        return [JobRaw(source_id=self.source_id, source_name="Fake", url="https://x", fetched_at=self._now())]


@pytest.fixture()
def registered_fake_source(monkeypatch):
    src = Source(
        source_id="faketest", display_name="Fake Test Source",
        source_type=SourceType.API, base_url="https://example.com",
        rate_limit_per_minute=6000, robots_txt_allowed=True,
        requires_auth=False, tos_note="Test fixture.", enabled=True,
    )
    monkeypatch.setattr("src.collectors.base_collector.SOURCES_BY_ID", {"faketest": src})
    return src


def test_collect_passes_market_object_through_unmodified_when_no_override(registered_fake_source):
    collector = _FakeCollector()
    market = _make_market(max_jobs_per_source=500)
    collector.collect(market)
    assert collector.fetch_raw_called_with.max_jobs_per_source == 500
    assert collector.fetch_raw_called_with.market_id == "test_market"


def test_collect_applies_source_override_via_dataclasses_replace(registered_fake_source):
    collector = _FakeCollector()
    market = _make_market(max_jobs_per_source=500, source_overrides={"faketest": 50})
    collector.collect(market)
    assert collector.fetch_raw_called_with.max_jobs_per_source == 50
    # Everything else on the replaced Market must be untouched.
    assert collector.fetch_raw_called_with.market_id == "test_market"


def test_disabled_source_raises_at_construction(monkeypatch):
    src = Source(
        source_id="faketest", display_name="Fake", source_type=SourceType.API,
        base_url="https://x", rate_limit_per_minute=60, robots_txt_allowed=True,
        requires_auth=False, tos_note="x", enabled=False,
    )
    monkeypatch.setattr("src.collectors.base_collector.SOURCES_BY_ID", {"faketest": src})
    with pytest.raises(ValueError, match="disabled"):
        _FakeCollector()


def test_robots_disallowed_source_returns_empty_list_without_calling_fetch_raw(monkeypatch):
    src = Source(
        source_id="faketest", display_name="Fake", source_type=SourceType.API,
        base_url="https://x", rate_limit_per_minute=60, robots_txt_allowed=False,
        requires_auth=False, tos_note="x", enabled=True,
    )
    monkeypatch.setattr("src.collectors.base_collector.SOURCES_BY_ID", {"faketest": src})
    collector = _FakeCollector()
    result = collector.collect(_make_market())
    assert result == []
    assert collector.fetch_raw_called_with is None
```

- [ ] **Step 5: Run tests to verify they fail, then implement, then verify they pass**

Run: `pytest tests/test_base_collector_market_object.py -v --basetemp=C:/Users/moham/AppData/Local/Temp/claude/d--vs-code-Job-Market-Intelligence/a7f807f9-3c99-49f5-9532-b27cedca2513/scratchpad/pytest-basetemp`
Expected before Steps 1-3's edits: FAIL (`self._source_cfg` / dict access errors). After applying Steps 1-3: PASS (4 tests).

- [ ] **Step 6: Commit**

```bash
git add src/collectors/base_collector.py tests/test_base_collector_market_object.py
git commit -m "feat: migrate BaseCollector to typed Source/Market objects"
```

---

### Task 5: Migrate `src/collectors/github_repo_collector.py`

**Files:**
- Modify: `src/collectors/github_repo_collector.py` (1165 lines total; this task touches the `RepoSpec` class at lines 136-145 and its 5 other reference sites, plus `_fetch_raw`/`_parse_repo_spec`)

**Interfaces:**
- Consumes: `GitHubRepoSpec` from `config/models.py` (Task 1, same field shape as this file's current local `RepoSpec`); `self._source: Source | None` from `BaseCollector` (Task 4).

This file already has its own internal `RepoSpec` frozen dataclass with the *exact* field shape `GitHubRepoSpec` was designed to match (`repo_owner`, `repo_name`, `branch_candidates`, `paths`, `parser_mode="auto"`, `follow_md_links=False`, `max_linked_files=10`, `section_contains=None`) - confirmed via `grep -rln "RepoSpec" --include="*.py" .`, which found no references outside this one file. This task removes the local class entirely and uses `config.models.GitHubRepoSpec` instead, since `Source.repos` (Task 2) is now already a `list[GitHubRepoSpec]` at definition time - the runtime dict-to-dataclass parsing this file used to do (`_parse_repo_spec()`) is no longer needed.

- [ ] **Step 1: Remove the local `RepoSpec` class and its now-unused import**

```python
# Before (line 26):
from dataclasses import dataclass

# After: remove this line entirely - dataclass is not used anywhere else in this file
```

```python
# Before (lines 133-145):
# ------------------------------ Config ----------------------------------


@dataclass(frozen=True)
class RepoSpec:
    repo_owner: str
    repo_name: str
    branch_candidates: list[str]
    paths: list[str]
    parser_mode: str = "auto"
    follow_md_links: bool = False
    max_linked_files: int = 10
    section_contains: Optional[list[str]] = None  # filter to a section whose heading contains any of these


# After: remove this entire block. Add this import near the top of the
# file instead (alongside the other project-local imports):
from config.models import GitHubRepoSpec
```

- [ ] **Step 2: Update `_fetch_raw()` to use `self._source.repos` directly, and remove `_parse_repo_spec()`**

```python
# Before:
    @BaseCollector._retry_decorator()
    def _fetch_raw(self, market: dict) -> list[JobRaw]:
        cfg = self._source_cfg
        repos_cfg = cfg.get("repos", [])
        if not repos_cfg:
            logger.warning("[%s] No repos configured (missing 'repos' list).", self.source_id)
            return []

        max_jobs = int(market.get("max_jobs_per_source", 5000))
        jobs: list[JobRaw] = []

        for rc in repos_cfg:
            spec = self._parse_repo_spec(rc)
            jobs.extend(self._collect_repo(spec, max_jobs=max_jobs - len(jobs)))
            if len(jobs) >= max_jobs:
                break

        return jobs[:max_jobs]

    def _parse_repo_spec(self, rc: dict) -> RepoSpec:
        return RepoSpec(
            repo_owner=rc["repo_owner"],
            repo_name=rc["repo_name"],
            branch_candidates=rc.get("branch_candidates") or [rc.get("branch", "main"), "main", "master", "dev"],
            paths=rc.get("paths") or ["README.md"],
            parser_mode=rc.get("parser_mode", "auto"),
            follow_md_links=bool(rc.get("follow_md_links", False)),
            max_linked_files=int(rc.get("max_linked_files", 10)),
            section_contains=rc.get("section_contains"),
        )

# After:
    @BaseCollector._retry_decorator()
    def _fetch_raw(self, market: Market) -> list[JobRaw]:
        repos_cfg = self._source.repos or []
        if not repos_cfg:
            logger.warning("[%s] No repos configured (missing 'repos' list).", self.source_id)
            return []

        max_jobs = int(market.max_jobs_per_source)
        jobs: list[JobRaw] = []

        for spec in repos_cfg:
            jobs.extend(self._collect_repo(spec, max_jobs=max_jobs - len(jobs)))
            if len(jobs) >= max_jobs:
                break

        return jobs[:max_jobs]
```

Note: `market: dict` in the `_fetch_raw` signature becomes `market: Market` - add `from config.models import Market` alongside the `GitHubRepoSpec` import from Step 1 if `Market` isn't already imported in this file (check first; it likely is not, since this file previously only used `market: dict`).

- [ ] **Step 3: Update the two remaining type-hint references from `RepoSpec` to `GitHubRepoSpec`**

```python
# Before:
    def _collect_repo(self, spec: RepoSpec, max_jobs: int) -> list[JobRaw]:

# After:
    def _collect_repo(self, spec: GitHubRepoSpec, max_jobs: int) -> list[JobRaw]:
```

```python
# Before:
    def _fetch_markdown(self, repo_tag: str, spec: RepoSpec, path: str) -> tuple[str, Optional[str]]:

# After:
    def _fetch_markdown(self, repo_tag: str, spec: GitHubRepoSpec, path: str) -> tuple[str, Optional[str]]:
```

- [ ] **Step 4: Update the class docstring's stale reference**

```python
# Before (lines 151-160):
class GitHubRepoCollector(BaseCollector):
    """
    Reads source config from config/sources.py.

    Required:
      - repos: list[dict] where each dict matches RepoSpec keys

    Notes:
      - source_id must exist in ALLOWED_SOURCES (BaseCollector enforces allowlist).
    """

# After:
class GitHubRepoCollector(BaseCollector):
    """
    Reads source config from config/sources.py.

    Required:
      - repos: list[GitHubRepoSpec] (config.models.GitHubRepoSpec)

    Notes:
      - source_id must exist in ALLOWED_SOURCES (BaseCollector enforces allowlist).
    """
```

- [ ] **Step 5: Write a regression test**

Create `tests/test_github_repo_collector_typed_repos.py`:

```python
"""
tests/test_github_repo_collector_typed_repos.py
───────────────────────────────────────────────
Regression coverage for GitHubRepoCollector's migration from a
per-instance _parse_repo_spec()/local RepoSpec to config.models.GitHubRepoSpec
read directly off self._source.repos (2026-07-19) - see
docs/superpowers/specs/2026-07-19-sources-markets-object-model-design.md.
"""
import pytest

from config.models import GitHubRepoSpec, Market, Source, SourceType
from src.collectors.github_repo_collector import GitHubRepoCollector


class _TestGitHubCollector(GitHubRepoCollector):
    source_id = "faketest_github"


@pytest.fixture()
def registered_github_source(monkeypatch):
    src = Source(
        source_id="faketest_github", display_name="Fake GitHub Source",
        source_type=SourceType.GITHUB_LIST, base_url="https://raw.githubusercontent.com",
        rate_limit_per_minute=6000, robots_txt_allowed=True, requires_auth=False,
        tos_note="Test fixture.", enabled=True,
        repos=[
            GitHubRepoSpec(
                repo_owner="octocat", repo_name="Hello-World",
                branch_candidates=["main"], paths=["README.md"],
            )
        ],
    )
    monkeypatch.setattr("src.collectors.base_collector.SOURCES_BY_ID", {"faketest_github": src})
    return src


def _make_market(**overrides):
    defaults = dict(
        market_id="test_market", display_name="Test Market",
        keywords=[], crawl_keywords=[], countries=["Global"],
        remote_filter=False, experience_levels=["mid"],
        salary_required=False, max_jobs_per_source=500,
    )
    defaults.update(overrides)
    return Market(**defaults)


def test_fetch_raw_uses_typed_repos_from_source(registered_github_source, monkeypatch):
    collector = _TestGitHubCollector()
    seen_specs = []

    def fake_collect_repo(self, spec, max_jobs):
        seen_specs.append(spec)
        return []

    monkeypatch.setattr(GitHubRepoCollector, "_collect_repo", fake_collect_repo)
    collector._fetch_raw(_make_market())

    assert len(seen_specs) == 1
    assert seen_specs[0].repo_owner == "octocat"
    assert seen_specs[0].repo_name == "Hello-World"


def test_no_repos_configured_returns_empty_list(monkeypatch):
    src = Source(
        source_id="faketest_github", display_name="Fake", source_type=SourceType.GITHUB_LIST,
        base_url="https://x", rate_limit_per_minute=6000, robots_txt_allowed=True,
        requires_auth=False, tos_note="x", enabled=True, repos=None,
    )
    monkeypatch.setattr("src.collectors.base_collector.SOURCES_BY_ID", {"faketest_github": src})
    collector = _TestGitHubCollector()
    assert collector._fetch_raw(_make_market()) == []
```

- [ ] **Step 6: Run the tests**

Run: `pytest tests/test_github_repo_collector_typed_repos.py -v --basetemp=C:/Users/moham/AppData/Local/Temp/claude/d--vs-code-Job-Market-Intelligence/a7f807f9-3c99-49f5-9532-b27cedca2513/scratchpad/pytest-basetemp`
Expected: PASS (2 tests)

- [ ] **Step 7: Commit**

```bash
git add src/collectors/github_repo_collector.py tests/test_github_repo_collector_typed_repos.py
git commit -m "feat: migrate GitHubRepoCollector to config.models.GitHubRepoSpec"
```

---

### Task 6: Migrate the remaining 25 collector files' market field access

**Files:**
- Modify: `src/collectors/adzuna_collector.py`, `arbeitnow_collector.py`, `ashby_collector.py`, `carbonteq_collector.py`, `dpl_collector.py`, `findwork_collector.py`, `findwork_crawler.py`, `graphqljobs_collector.py`, `greenhouse_collector.py`, `himalayas_collector.py`, `himalayas_rss_collector.py`, `hireweb3_collector.py`, `jobicy_collector.py`, `jooble_collector.py`, `jsearch_collector.py`, `pakistanjobsbank_collector.py`, `remotive_collector.py`, `softwarefinder_collector.py`, `tenpearls_collector.py`, `themuse_collector.py`, `usajobs_collector.py`, `venturedive_collector.py`, `workable_collector.py`, `workday_collector.py`, `xgrid_collector.py`

**Interfaces:**
- Consumes: `Market` from `config/models.py` (Task 1); `BaseCollector._fetch_raw(self, market: Market)` contract (Task 4).

Every change below is the same mechanical substitution: `market.get("field", default)` → `market.field`, `market["field"]` → `market.field`, with the now-redundant inline defaults removed (once `Market` is constructed, `max_jobs_per_source`/`keywords`/etc. are always present - the `, 200` / `, []` fallbacks were only ever needed for possibly-incomplete dicts). Also change each file's `_fetch_raw(self, market: dict)` signature to `_fetch_raw(self, market: Market)`, and add `from config.models import Market` to each file's imports if not already present (check each file first - none of these 25 files currently import from `config.models`).

- [ ] **Step 1: `adzuna_collector.py`** (4 call sites, lines 73-74, 237, 243)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        keywords = market.get("keywords", [])
        ...
        logger.info("[adzuna] Collected %d raw jobs for market %s", len(results), market.get("market_id"))
        ...
        market_countries = market.get("countries", [])

# After:
        max_jobs = market.max_jobs_per_source
        keywords = market.keywords
        ...
        logger.info("[adzuna] Collected %d raw jobs for market %s", len(results), market.market_id)
        ...
        market_countries = market.countries
```

- [ ] **Step 2: `arbeitnow_collector.py`** (2 call sites, lines 47, 53)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        ...
        keywords = market.get("keywords", [])

# After:
        max_jobs = market.max_jobs_per_source
        ...
        keywords = market.keywords
```

- [ ] **Step 3: `ashby_collector.py`** (2 call sites, lines 202-203)

```python
# Before:
        keywords = [k.lower() for k in market.get("keywords", [])]
        max_jobs = market.get("max_jobs_per_source")

# After:
        keywords = [k.lower() for k in market.keywords]
        max_jobs = market.max_jobs_per_source
```

- [ ] **Step 4: `carbonteq_collector.py`** (2 call sites, lines 146-147) - identical pattern to Step 3

```python
# Before:
        keywords = [k.lower() for k in market.get("keywords", [])]
        max_jobs = market.get("max_jobs_per_source")

# After:
        keywords = [k.lower() for k in market.keywords]
        max_jobs = market.max_jobs_per_source
```

- [ ] **Step 5: `dpl_collector.py`** (2 call sites, lines 168-169) - identical pattern to Step 3

```python
# Before:
        keywords = [k.lower() for k in market.get("keywords", [])]
        max_jobs = market.get("max_jobs_per_source")

# After:
        keywords = [k.lower() for k in market.keywords]
        max_jobs = market.max_jobs_per_source
```

- [ ] **Step 6: `findwork_collector.py`** (4 call sites, lines 96-97, 119, 265)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        keywords = market.get("keywords", [])
        ...
            if market.get("remote_filter"):
        ...
            len(results), market.get("market_id"),

# After:
        max_jobs = market.max_jobs_per_source
        keywords = market.keywords
        ...
            if market.remote_filter:
        ...
            len(results), market.market_id,
```

- [ ] **Step 7: `findwork_crawler.py`** (2 call sites, lines 380-381)

```python
# Before:
        crawl_keywords = market.get("crawl_keywords", [])
        market_id = market.get("market_id", "unknown")

# After:
        crawl_keywords = market.crawl_keywords
        market_id = market.market_id
```

- [ ] **Step 8: `graphqljobs_collector.py`** (2 call sites, lines 39-40) - identical pattern to Step 2

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        keywords = market.get("keywords", [])

# After:
        max_jobs = market.max_jobs_per_source
        keywords = market.keywords
```

- [ ] **Step 9: `greenhouse_collector.py`** (2 call sites, lines 291-292) - identical pattern to Step 3

```python
# Before:
        keywords = [k.lower() for k in market.get("keywords", [])]
        max_jobs = market.get("max_jobs_per_source")

# After:
        keywords = [k.lower() for k in market.keywords]
        max_jobs = market.max_jobs_per_source
```

- [ ] **Step 10: `himalayas_collector.py`** (2 call sites, lines 72-73) - identical pattern to Step 2

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        keywords = market.get("keywords", [])

# After:
        max_jobs = market.max_jobs_per_source
        keywords = market.keywords
```

- [ ] **Step 11: `himalayas_rss_collector.py`** (3 call sites, lines 43-44, 114)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        keywords = market.get("keywords", [])
        ...
            logger.info("[himalayas_rss] Collected %d raw jobs for market %s", len(results), market.get("market_id"))

# After:
        max_jobs = market.max_jobs_per_source
        keywords = market.keywords
        ...
            logger.info("[himalayas_rss] Collected %d raw jobs for market %s", len(results), market.market_id)
```

- [ ] **Step 12: `hireweb3_collector.py`** (3 call sites, lines 47-48, 140)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        keywords = market.get("keywords", [])
        ...
            logger.info("[hireweb3] Collected %d raw jobs for market %s", len(results), market.get("market_id"))

# After:
        max_jobs = market.max_jobs_per_source
        keywords = market.keywords
        ...
            logger.info("[hireweb3] Collected %d raw jobs for market %s", len(results), market.market_id)
```

- [ ] **Step 13: `jobicy_collector.py`** (3 call sites, lines 61-62, 194)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        keywords = market.get("keywords", [])
        ...
                   len(results), market.get("market_id"), len(all_jobs), filtered_count)

# After:
        max_jobs = market.max_jobs_per_source
        keywords = market.keywords
        ...
                   len(results), market.market_id, len(all_jobs), filtered_count)
```

- [ ] **Step 14: `jooble_collector.py`** (4 call sites, lines 61-63, 244)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        keywords = market.get("keywords", [])
        countries = market.get("countries", [])
        ...
                   len(results), market.get("market_id", "unknown"))

# After:
        max_jobs = market.max_jobs_per_source
        keywords = market.keywords
        countries = market.countries
        ...
                   len(results), market.market_id)
```

- [ ] **Step 15: `jsearch_collector.py`** (3 call sites, lines 74, 82-83)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        ...
        keywords = market["keywords"]
        countries = market.get("countries", ["United States"])

# After:
        max_jobs = market.max_jobs_per_source
        ...
        keywords = market.keywords
        countries = market.countries or ["United States"]
```

Note the last line: `market.countries` is always a list (never absent) on a constructed `Market`, but every current market in `config/markets.py` sets a non-empty `countries` list, so `market.countries or ["United States"]` preserves the exact fallback behavior only for the theoretical case of an empty list, matching today's `.get(..., default)` semantics for an empty-but-present value (dict `.get()` would NOT have applied the default for an empty list either, since the key would be present - so `market.countries or [...]` is actually slightly more defensive than the original; this is acceptable since it can only ever matter for a market nobody has configured with `countries=[]`).

- [ ] **Step 16: `pakistanjobsbank_collector.py`** (2 call sites, lines 317, 425)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source")
        ...
            market.get("market_id"), dates_crawled, len(results), state["backfill_complete"],

# After:
        max_jobs = market.max_jobs_per_source
        ...
            market.market_id, dates_crawled, len(results), state["backfill_complete"],
```

- [ ] **Step 17: `remotive_collector.py`** (2 call sites, lines 34, 36)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 500)
        ...
        for keyword in market["keywords"]:

# After:
        max_jobs = market.max_jobs_per_source
        ...
        for keyword in market.keywords:
```

- [ ] **Step 18: `softwarefinder_collector.py`** (2 call sites, lines 136-137) - identical pattern to Step 3

```python
# Before:
        keywords = [k.lower() for k in market.get("keywords", [])]
        max_jobs = market.get("max_jobs_per_source")

# After:
        keywords = [k.lower() for k in market.keywords]
        max_jobs = market.max_jobs_per_source
```

- [ ] **Step 19: `tenpearls_collector.py`** (2 call sites, lines 303-304) - identical pattern to Step 3

```python
# Before:
        keywords = [k.lower() for k in market.get("keywords", [])]
        max_jobs = market.get("max_jobs_per_source")

# After:
        keywords = [k.lower() for k in market.keywords]
        max_jobs = market.max_jobs_per_source
```

- [ ] **Step 20: `themuse_collector.py`** (2 call sites, lines 49, 53) - identical pattern to Step 2

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        ...
        keywords = market.get("keywords", [])

# After:
        max_jobs = market.max_jobs_per_source
        ...
        keywords = market.keywords
```

- [ ] **Step 21: `usajobs_collector.py`** (2 call sites, lines 66-67)

```python
# Before:
        max_jobs = market.get("max_jobs_per_source", 200)
        keywords = market.get("keywords", ["technology"])

# After:
        max_jobs = market.max_jobs_per_source
        keywords = market.keywords or ["technology"]
```

- [ ] **Step 22: `venturedive_collector.py`** (2 call sites, lines 249-250) - identical pattern to Step 3

```python
# Before:
        keywords = [k.lower() for k in market.get("keywords", [])]
        max_jobs = market.get("max_jobs_per_source")

# After:
        keywords = [k.lower() for k in market.keywords]
        max_jobs = market.max_jobs_per_source
```

- [ ] **Step 23: `workable_collector.py`** (2 call sites, lines 263-264) - identical pattern to Step 3

```python
# Before:
        keywords = [k.lower() for k in market.get("keywords", [])]
        max_jobs = market.get("max_jobs_per_source")

# After:
        keywords = [k.lower() for k in market.keywords]
        max_jobs = market.max_jobs_per_source
```

- [ ] **Step 24: `workday_collector.py`** (2 call sites, lines 203-204) - identical pattern to Step 3

```python
# Before:
        keywords = [k.lower() for k in market.get("keywords", [])]
        max_jobs = market.get("max_jobs_per_source")

# After:
        keywords = [k.lower() for k in market.keywords]
        max_jobs = market.max_jobs_per_source
```

- [ ] **Step 25: `xgrid_collector.py`** (2 call sites, lines 156-157) - identical pattern to Step 3

```python
# Before:
        keywords = [k.lower() for k in market.get("keywords", [])]
        max_jobs = market.get("max_jobs_per_source")

# After:
        keywords = [k.lower() for k in market.keywords]
        max_jobs = market.max_jobs_per_source
```

- [ ] **Step 26: Update every file's `_fetch_raw` signature and add the `Market` import**

In each of the 25 files touched above, change:

```python
    def _fetch_raw(self, market: dict) -> list[JobRaw]:
```

to:

```python
    def _fetch_raw(self, market: "Market") -> list[JobRaw]:
```

and add `from config.models import Market` to each file's import block (grouped with that file's other project-local imports, typically near `from src.collectors.base_collector import BaseCollector`). (`market: "Market"` as a forward-reference string only matters if a given file already does `from __future__ import annotations`; check each file - if present, the plain unquoted `market: Market` form works identically and is preferred for consistency with the rest of this codebase.)

- [ ] **Step 27: Run the full test suite**

Run: `pytest tests -q --basetemp=C:/Users/moham/AppData/Local/Temp/claude/d--vs-code-Job-Market-Intelligence/a7f807f9-3c99-49f5-9532-b27cedca2513/scratchpad/pytest-basetemp`
Expected: same pass count as the baseline before this plan started, plus this plan's new tests, minus zero (no existing test in the suite directly constructs a market dict for any of these 25 files - confirmed via `grep -rln "TARGET_MARKETS\|market\s*=\s*{" tests/*.py` returning no matches for these collectors specifically). One known pre-existing unrelated failure (`test_login_rejects_external_next_target`) is expected and not caused by this plan.

- [ ] **Step 28: Commit**

```bash
git add src/collectors/adzuna_collector.py src/collectors/arbeitnow_collector.py src/collectors/ashby_collector.py src/collectors/carbonteq_collector.py src/collectors/dpl_collector.py src/collectors/findwork_collector.py src/collectors/findwork_crawler.py src/collectors/graphqljobs_collector.py src/collectors/greenhouse_collector.py src/collectors/himalayas_collector.py src/collectors/himalayas_rss_collector.py src/collectors/hireweb3_collector.py src/collectors/jobicy_collector.py src/collectors/jooble_collector.py src/collectors/jsearch_collector.py src/collectors/pakistanjobsbank_collector.py src/collectors/remotive_collector.py src/collectors/softwarefinder_collector.py src/collectors/tenpearls_collector.py src/collectors/themuse_collector.py src/collectors/usajobs_collector.py src/collectors/venturedive_collector.py src/collectors/workable_collector.py src/collectors/workday_collector.py src/collectors/xgrid_collector.py
git commit -m "feat: migrate remaining 25 collectors to typed Market attribute access"
```

---

### Task 7: Migrate `src/orchestrator.py` and `web_viewer.py` - final integration

**Files:**
- Modify: `src/orchestrator.py` (lines 106, 154, 165-179 - import, enabled-check, `run_ingestion`'s allowlist check and signature)
- Modify: `web_viewer.py` (lines 1891-1892 - the one `TARGET_MARKETS` lookup)
- Test: `tests/test_orchestrator_typed_config.py`

**Interfaces:**
- Consumes: everything from Tasks 1-6 - this is the final task where the whole pipeline (collector construction, market iteration, ingestion) is exercised end-to-end with real `config/sources.py`/`config/markets.py` data.

- [ ] **Step 1: Update `src/orchestrator.py`'s `SOURCES_BY_ID` enabled-check**

```python
# Before (line 154):
    if source_id in SOURCES_BY_ID and SOURCES_BY_ID[source_id].get("enabled", False):

# After:
    if source_id in SOURCES_BY_ID and SOURCES_BY_ID[source_id].enabled:
```

- [ ] **Step 2: Update `run_ingestion()`'s allowlist check and signature**

```python
# Before:
def run_ingestion(market: dict, run: RunContext) -> None:
    """Collect → Normalize → Dedupe → Extract Skills → Store."""
    market_id = market["market_id"]
    logger.info("[orchestrator] ── INGESTION START: %s ──", market_id)

    all_jobs_raw = []

    # 1. Collect - track per source
    source_allowlist = market.get("source_allowlist")
    for collector in COLLECTORS:
        # A market may restrict itself to a subset of sources (e.g. a
        # single-source, all-categories market like pakistan_jobs_all).
        # Absent = run every registered collector, as before.
        if source_allowlist is not None and collector.source_id not in source_allowlist:
            continue

# After:
def run_ingestion(market: Market, run: RunContext) -> None:
    """Collect → Normalize → Dedupe → Extract Skills → Store."""
    market_id = market.market_id
    logger.info("[orchestrator] ── INGESTION START: %s ──", market_id)

    all_jobs_raw = []

    # 1. Collect - track per source
    for collector in COLLECTORS:
        # A market may restrict itself to a subset of sources (e.g. a
        # single-source, all-categories market like pakistan_jobs_all).
        # Absent = run every registered collector, as before.
        if not market.allows_source(collector.source_id):
            continue
```

Add `from config.models import Market` to `src/orchestrator.py`'s imports (alongside the existing `from config.sources import SOURCES_BY_ID` at line 106).

- [ ] **Step 3: Update `run_analytics_and_report()`'s signature and body**

```python
# Before:
def run_analytics_and_report(
    market: dict,
    week_start: date,
    run: RunContext,
    generate_html: bool = False,
) -> None:
    """Compute analytics → generate all report files → publish (manual mode)."""
    market_id = market["market_id"]

# After:
def run_analytics_and_report(
    market: Market,
    week_start: date,
    run: RunContext,
    generate_html: bool = False,
) -> None:
    """Compute analytics → generate all report files → publish (manual mode)."""
    market_id = market.market_id
```

Later in the same function:

```python
# Before:
    generate_free_report(metrics, remote_ratio, output_dir, market.get("display_name", market_id), week_str)
    generate_premium_report(metrics, co_occ, remote_ratio, output_dir, market.get("display_name", market_id), week_str)

# After:
    generate_free_report(metrics, remote_ratio, output_dir, market.display_name, week_str)
    generate_premium_report(metrics, co_occ, remote_ratio, output_dir, market.display_name, week_str)
```

(`market.display_name` is always present on a constructed `Market` - the `market_id` fallback in the original `.get("display_name", market_id)` was only ever a defense against a possibly-incomplete dict.)

- [ ] **Step 4: Update `run_pipeline_for_market()`'s signature and body**

```python
# Before:
def run_pipeline_for_market(
    market: dict,
    mode: str,
    week_start: date,
    generate_html: bool = False,
) -> RunContext:
    """
    Run the full (or partial) pipeline for one market.
    All errors are caught and recorded in RunContext — never bubbled up.
    Returns the RunContext with accumulated stats.
    """
    market_id = market["market_id"]

# After:
def run_pipeline_for_market(
    market: Market,
    mode: str,
    week_start: date,
    generate_html: bool = False,
) -> RunContext:
    """
    Run the full (or partial) pipeline for one market.
    All errors are caught and recorded in RunContext — never bubbled up.
    Returns the RunContext with accumulated stats.
    """
    market_id = market.market_id
```

- [ ] **Step 5: Update `run_backfill()`'s body**

```python
# Before:
    while current <= end and current < today_week:
        for market in TARGET_MARKETS:
            market_id = market["market_id"]

# After:
    while current <= end and current < today_week:
        for market in TARGET_MARKETS:
            market_id = market.market_id
```

(`run_backfill()` itself has no `market: dict` parameter to change - it iterates `TARGET_MARKETS` directly, which is already `list[Market]` as of Task 3.)

- [ ] **Step 6: Update `web_viewer.py`'s `TARGET_MARKETS` lookup**

```python
# Before (line 1892):
    market_display_names = {m["market_id"]: m["display_name"] for m in TARGET_MARKETS}

# After:
    market_display_names = {m.market_id: m.display_name for m in TARGET_MARKETS}
```

- [ ] **Step 7: Write the integration test**

Create `tests/test_orchestrator_typed_config.py`:

```python
"""
tests/test_orchestrator_typed_config.py
───────────────────────────────────────────────
Regression coverage for orchestrator.py's migration to typed Source/Market
objects (2026-07-19) - see
docs/superpowers/specs/2026-07-19-sources-markets-object-model-design.md.
"""
from config.models import Market


def test_pakistan_jobs_all_market_allows_only_pakistanjobsbank():
    from config.markets import TARGET_MARKETS
    market = next(m for m in TARGET_MARKETS if m.market_id == "pakistan_jobs_all")
    assert market.allows_source("pakistanjobsbank") is True
    assert market.allows_source("remotive") is False


def test_ai_ml_global_market_allows_every_source():
    from config.markets import TARGET_MARKETS
    market = next(m for m in TARGET_MARKETS if m.market_id == "ai_ml_global")
    assert market.allows_source("remotive") is True
    assert market.allows_source("anything_at_all") is True


def test_collectors_list_only_contains_enabled_sources():
    from src.orchestrator import COLLECTORS
    from config.sources import SOURCES_BY_ID
    for collector in COLLECTORS:
        assert SOURCES_BY_ID[collector.source_id].enabled is True


def test_orchestrator_module_imports_without_error():
    # The single point every Source/Market gets instantiated and every
    # collector gets constructed - if any of Tasks 1-7's migrations left
    # a stray dict-access call site, this raises at import time.
    import importlib
    import src.orchestrator
    importlib.reload(src.orchestrator)
```

- [ ] **Step 8: Run the full test suite**

Run: `pytest tests -q --basetemp=C:/Users/moham/AppData/Local/Temp/claude/d--vs-code-Job-Market-Intelligence/a7f807f9-3c99-49f5-9532-b27cedca2513/scratchpad/pytest-basetemp`
Expected: same pass count as the baseline before this plan started, plus every test added across Tasks 1-7. One known pre-existing unrelated failure (`test_login_rejects_external_next_target`).

- [ ] **Step 9: Final sanity check - the whole pipeline's construction path**

Run: `python -c "import src.orchestrator; print(len(src.orchestrator.COLLECTORS), 'collectors constructed'); from config.markets import TARGET_MARKETS; print(len(TARGET_MARKETS), 'markets loaded')"`
Expected: prints two lines, e.g. `25 collectors constructed` (or however many `ENABLED_SOURCES` currently has - matches `ENABLED_SOURCES`'s count from `config/sources.py`, not `ALLOWED_SOURCES`'s full count of 35 [corrected during Task 2 from this plan's original miscount of 34 - see tests/test_sources_config_data_preserved.py's module docstring], since disabled sources are skipped) and `4 markets loaded`. No traceback - confirms every `Source`/`Market` in both config files constructs successfully (including passing `Source.__post_init__`'s `tos_note` validation) and every enabled collector class instantiates against the new typed config without error.

- [ ] **Step 10: Commit**

```bash
git add src/orchestrator.py web_viewer.py tests/test_orchestrator_typed_config.py
git commit -m "feat: migrate orchestrator.py and web_viewer.py to typed Source/Market objects"
```
