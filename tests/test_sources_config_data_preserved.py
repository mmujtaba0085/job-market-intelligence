"""
tests/test_sources_config_data_preserved.py
───────────────────────────────────────────────
Confirms config/sources.py's migration from dict literals to Source(...)
objects (2026-07-19) didn't silently drop or alter any source - see
docs/superpowers/specs/2026-07-19-sources-markets-object-model-design.md.

Note: the implementation plan's Task 2 brief describes ALLOWED_SOURCES as
having 34 entries. A direct count of the pre-migration file (both by
grepping "source_id" keys and by importing the original dict-based module)
confirmed 35 top-level source entries - the brief's figure was a stale/
miscounted total (config/sources.py has not been touched by any commit
since long before this plan was written), not a sign that a source should
be dropped. All 35 real entries were converted and are asserted here;
see task-2-report.md for the full verification trail.
"""
from config.models import Source, SourceType
from config.sources import ALLOWED_SOURCES, ENABLED_SOURCES, SOURCES_BY_ID


def test_all_sources_are_source_instances():
    assert len(ALLOWED_SOURCES) == 35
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
