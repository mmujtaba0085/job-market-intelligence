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


def test_run_ingestion_dispatch_actually_skips_disallowed_collector():
    """
    Proves that orchestrator.run_ingestion()'s real dispatch loop - not
    just Market.allows_source() in isolation - honors a market's
    source_allowlist. pakistan_jobs_all only allows "pakistanjobsbank",
    so a collector for any other source_id must never be handed a job to
    do for this market. This is the exact wiring a reviewer flagged as
    load-bearing for keeping usajobs_collector.py's `market.keywords or
    ["technology"]` fallback safely unreachable against
    pakistan_jobs_all/pakistan_company_boards (both have keywords=[]
    present-but-empty) - it stays inert only because those markets'
    allowlists correctly exclude usajobs from ever being dispatched, and
    that exclusion is enforced here, in run_ingestion()'s loop.
    """
    from unittest.mock import MagicMock

    from config.markets import TARGET_MARKETS
    from src.orchestrator import COLLECTORS, run_ingestion
    from src.run_manager import RunContext

    market = next(m for m in TARGET_MARKETS if m.market_id == "pakistan_jobs_all")
    assert market.source_allowlist == ["pakistanjobsbank"]

    # Sanity: COLLECTORS must actually contain at least one collector for a
    # source NOT in this market's allowlist, otherwise the test can't prove
    # anything was actually skipped.
    disallowed = [c for c in COLLECTORS if not market.allows_source(c.source_id)]
    assert disallowed, "expected at least one registered collector outside pakistan_jobs_all's allowlist"

    # Replace every real collector's .collect() with a mock that records
    # whether it was called, without doing any real network I/O.
    originals = {}
    for collector in COLLECTORS:
        originals[collector.source_id] = collector.collect
        collector.collect = MagicMock(return_value=[])

    try:
        run = RunContext(market_id=market.market_id, week="2026-30")
        run_ingestion(market, run)

        for collector in COLLECTORS:
            if market.allows_source(collector.source_id):
                if collector.source_id == "pakistanjobsbank":
                    collector.collect.assert_called_once()
            else:
                collector.collect.assert_not_called()
    finally:
        for collector in COLLECTORS:
            collector.collect = originals[collector.source_id]
