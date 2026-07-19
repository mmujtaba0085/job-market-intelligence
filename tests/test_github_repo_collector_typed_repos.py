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
