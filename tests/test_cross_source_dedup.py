"""Cross-board duplicate linking (src/cross_source_dedup.py)."""
import sqlite3
from datetime import date

import pytest

import src.storage.db as db
from src import cross_source_dedup as csd
from src.storage.models import JobNormalized


# ─── Normalization ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("a,b", [
    ("Sr. Backend Engineer (Python)", "Senior Backend Engineer"),
    ("Senior Software Engineer - Remote", "senior software engineer"),
    ("Front End Developer [Full-time]", "Frontend Developer"),
    ("Jr. QA Engineer", "Junior Quality Assurance Engineer"),
])
def test_title_variants_normalize_to_same_key(a, b):
    assert csd.normalize_title(a) == csd.normalize_title(b)


@pytest.mark.parametrize("a,b", [
    ("Acme Technologies (Pvt.) Ltd.", "Acme Technologies"),
    ("The Acme Company, Inc.", "acme"),
    ("Smith & Sons GmbH", "Smith and Sons"),
])
def test_company_suffixes_are_stripped(a, b):
    assert csd.normalize_company(a) == csd.normalize_company(b)


def test_location_uses_first_place_and_collapses_remote():
    assert csd.normalize_location("Lahore, Punjab, Pakistan") == "lahore"
    assert csd.normalize_location("Lahore - PK") == "lahore"
    assert csd.normalize_location("Remote - US") == "remote"
    assert csd.normalize_location("Worldwide") == "remote"
    assert csd.normalize_location("", "PK") == "pk"


def test_fingerprint_is_stable_across_variants():
    a = csd.compute_keys("Sr. Python Developer", "Acme Ltd", "Karachi, Pakistan")
    b = csd.compute_keys("Senior Python Developer", "ACME", "Karachi")
    assert a.fingerprint == b.fingerprint
    assert a.block == b.block


def test_similarity_rejects_different_seniority():
    assert csd.title_similarity("senior data engineer", "junior data engineer") == 0.0
    assert csd.title_similarity("backend engineer python", "python backend engineer") == 1.0
    assert csd.title_similarity("data platform engineer", "data platforms engineer") >= csd.FUZZY_THRESHOLD


def test_similarity_rejects_conflicting_numbers():
    a = csd.normalize_title("School-Based Social Worker, Gr. 9-12 (SY26-27)")
    b = csd.normalize_title("School-Based Social Worker Gr. K0-1 (SY26-27)")
    assert csd.title_similarity(a, b) == 0.0
    # a number on one side only (a year, a req id) does not block a match
    a = csd.normalize_title("AI Development Intern")
    b = csd.normalize_title("AI Development Intern, 2026")
    assert csd.title_similarity(a, b) >= csd.FUZZY_THRESHOLD


# ─── Storage ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "_OPERATIONAL_DB_PATH", tmp_path / "operational.sqlite")
    monkeypatch.setattr(db, "_SERVING_A_PATH", tmp_path / "serving_a.sqlite")
    monkeypatch.setattr(db, "_SERVING_B_PATH", tmp_path / "serving_b.sqlite")
    monkeypatch.setattr(db, "_BUFFER_DB_PATH", tmp_path / "buffer.sqlite")
    monkeypatch.setattr(db, "_POINTER_PATH", tmp_path / "serving_pointer.txt")
    monkeypatch.setattr(db, "_ROTATION_LOCK_PATH", tmp_path / ".rotation.lock")
    monkeypatch.setattr(db, "_MIGRATION_LOCK_PATH", tmp_path / ".migrations.lock")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "jobs.sqlite")
    db.run_migrations()
    return tmp_path


def _job(key, title, company="Acme Ltd", location="Lahore, Pakistan", source="BoardA",
         posted=date(2026, 12, 1), desc=None):
    return JobNormalized(
        url_hash=f"u-{key}", canonical_hash=f"c-{key}", description_hash=f"d-{key}",
        job_group_id=f"g-{key}"[:16], market_id="m", source_name=source,
        title=title, normalized_title=title, normalization_confidence=1.0,
        company=company, country="PK", location=location, remote_type="on-site",
        posted_date=posted, salary_min=None, salary_max=None, currency=None,
        description_text=desc or f"description {key}", url=f"https://{source}.example/{key}",
    )


def _row(job_id):
    conn = db.get_connection()
    try:
        return conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
    finally:
        conn.close()


def test_migration_adds_columns_and_view(isolated_db):
    conn = db.get_connection()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
    views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
    conn.close()
    assert {"dedup_fingerprint", "dedup_block", "canonical_job_id", "dedup_match", "dedup_score"} <= cols
    assert "unique_jobs" in views
    db.run_migrations()  # idempotent


def test_same_job_on_two_boards_is_linked_not_dropped(isolated_db):
    first, s1 = db.upsert_job(_job("a", "Senior Python Developer", source="Rozee"))
    second, s2 = db.upsert_job(_job("b", "Sr. Python Developer", company="ACME", location="Lahore",
                                    source="Indeed"))
    assert (s1, s2) == ("inserted", "inserted")  # both rows kept
    assert _row(first)["canonical_job_id"] is None
    assert _row(second)["canonical_job_id"] == first
    assert _row(second)["dedup_match"] == "exact"

    conn = db.get_connection()
    unique = conn.execute("SELECT COUNT(*) FROM unique_jobs").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    conn.close()
    assert (unique, total) == (1, 2)


def test_fuzzy_title_match_links(isolated_db):
    first, _ = db.upsert_job(_job("a", "Data Platform Engineer", source="Rozee"))
    second, _ = db.upsert_job(_job("b", "Data Platforms Engineer", source="Indeed"))
    row = _row(second)
    assert row["canonical_job_id"] == first
    assert row["dedup_match"] == "fuzzy"
    assert row["dedup_score"] >= csd.FUZZY_THRESHOLD


def test_third_copy_points_at_original_canonical(isolated_db):
    first, _ = db.upsert_job(_job("a", "Backend Engineer", source="A"))
    db.upsert_job(_job("b", "Backend Engineer", source="B"))
    third, _ = db.upsert_job(_job("c", "Backend Engineer", source="C"))
    assert _row(third)["canonical_job_id"] == first


@pytest.mark.parametrize("kwargs", [
    {"source": "BoardA"},                                   # same board: leave to existing dedup
    {"source": "B", "title": "Junior Backend Engineer"},     # different seniority
    {"source": "B", "company": "Globex"},                    # different company
    {"source": "B", "location": "Karachi, Pakistan"},        # different city
    {"source": "B", "posted": date(2026, 6, 1)},             # outside the match window
])
def test_non_duplicates_stay_separate(isolated_db, kwargs):
    db.upsert_job(_job("a", "Senior Backend Engineer", source="BoardA"))
    params = {"title": "Senior Backend Engineer", **kwargs}
    second, status = db.upsert_job(_job("b", **params))
    assert status == "inserted"
    assert _row(second)["canonical_job_id"] is None


def test_backfill_links_existing_rows_oldest_first(isolated_db):
    a, _ = db.upsert_job(_job("a", "ML Engineer", source="A"))
    b, _ = db.upsert_job(_job("b", "Machine Learning Engineer", source="B"))
    conn = db.get_connection()
    with conn:  # simulate rows stored before this feature existed
        conn.execute("UPDATE jobs SET dedup_fingerprint=NULL, dedup_block=NULL,"
                     " canonical_job_id=NULL, dedup_match=NULL, dedup_score=NULL")
    with conn:
        stats = csd.backfill(conn)
    conn.close()
    assert stats == {"processed": 2, "exact": 1, "fuzzy": 0}
    assert _row(a)["canonical_job_id"] is None
    assert _row(b)["canonical_job_id"] == a


def test_link_failure_never_blocks_insert(isolated_db, monkeypatch):
    def boom(*_a, **_k):
        raise sqlite3.OperationalError("simulated")
    monkeypatch.setattr(csd, "find_canonical", boom)
    job_id, status = db.upsert_job(_job("a", "Anything", source="A"))
    assert status == "inserted" and _row(job_id) is not None
