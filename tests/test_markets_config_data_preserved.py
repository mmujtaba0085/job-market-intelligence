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
