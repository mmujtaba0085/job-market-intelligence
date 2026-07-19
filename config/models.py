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
