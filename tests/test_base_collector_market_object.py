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
