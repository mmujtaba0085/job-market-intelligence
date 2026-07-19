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
