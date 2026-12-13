"""
src/cross_source_dedup.py
──────────────────────────
Cross-board duplicate detection.

The existing two hashes in upsert_job() only catch the same posting seen
twice: url_hash (same source + URL) and canonical_hash (title + company +
first 200 chars of description). The same job syndicated to several boards
has a different URL on each and usually a reworded or truncated
description, so it slips past both and is counted once per board.

This module links those copies instead of dropping them:

  * normalize title / company / location into comparison keys
  * dedup_fingerprint = sha256(title_key | company_key | location_key)
    -> exact cross-board match
  * dedup_block       = sha256(company_key | location_key)
    -> candidate set for a fuzzy title match (same seniority required)
  * the later copy gets canonical_job_id = the earliest matching job;
    canonical rows keep canonical_job_id NULL. No row is ever deleted or
    rewritten beyond these new columns, so existing data stays intact.

Only jobs from a *different* source_name are linked, and only when both
were first seen / posted within MATCH_WINDOW_DAYS of each other, so a
company re-opening the same role months later is not folded together.

Use the `unique_jobs` view (one row per real-world job) where counts
should not double-count syndicated postings.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from difflib import SequenceMatcher
from typing import Optional

logger = logging.getLogger(__name__)

FUZZY_THRESHOLD = 0.90
MATCH_WINDOW_DAYS = 45

# ─── Normalization ────────────────────────────────────────────────────────────

_TITLE_ABBREVIATIONS = {
    "sr": "senior",
    "snr": "senior",
    "jr": "junior",
    "jnr": "junior",
    "mgr": "manager",
    "eng": "engineer",
    "engr": "engineer",
    "dev": "developer",
    "sw": "software",
    "swe": "software engineer",
    "assoc": "associate",
    "asst": "assistant",
    "front end": "frontend",
    "back end": "backend",
    "full stack": "fullstack",
    "fullstack": "fullstack",
    "ml": "machine learning",
    "ai": "artificial intelligence",
    "qa": "quality assurance",
}

# Words that describe the arrangement, not the role.
_TITLE_NOISE = {
    "remote", "hybrid", "onsite", "on site", "wfh", "work from home",
    "full time", "fulltime", "part time", "parttime", "contract", "permanent",
    "urgent", "hiring", "immediate joiner", "immediate joining",
}

_SENIORITY_WORDS = {
    "intern", "internship", "trainee", "junior", "associate", "mid", "senior",
    "staff", "principal", "lead", "head", "director", "vp", "chief",
    "i", "ii", "iii", "iv",
}

_COMPANY_SUFFIXES = {
    "inc", "incorporated", "llc", "llp", "ltd", "limited", "pvt", "private",
    "plc", "gmbh", "ag", "sa", "bv", "nv", "pte", "pty", "co", "corp",
    "corporation", "company", "group", "holdings",
}

_REMOTE_LOCATIONS = {
    "remote", "anywhere", "worldwide", "global", "work from home", "wfh",
}


def _ascii_fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def _clean_words(text: str) -> str:
    text = text.replace("&", " and ").replace("+", " plus ")
    text = re.sub(r"[^a-z0-9#]+", " ", text)  # keep c#, f#
    return re.sub(r"\s+", " ", text).strip()


def _replace_phrases(text: str, mapping: dict[str, str]) -> str:
    # Longest phrases first so "front end" wins over "end".
    for src in sorted(mapping, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(src)}\b", mapping[src], text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_title(title: str) -> str:
    """'Sr. Backend Engineer (Python) - Remote' -> 'senior backend engineer'."""
    text = _ascii_fold(title)
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]|\{[^}]*\}", " ", text)
    text = _clean_words(text)
    text = _replace_phrases(text, _TITLE_ABBREVIATIONS)
    text = _replace_phrases(text, {w: "" for w in _TITLE_NOISE})
    return text


def normalize_company(company: str) -> str:
    """'Acme Technologies (Pvt.) Ltd.' -> 'acme technologies'."""
    text = _clean_words(_ascii_fold(company))
    words = text.split()
    if words and words[0] == "the":
        words = words[1:]
    while words and words[-1] in _COMPANY_SUFFIXES:
        words.pop()
    return " ".join(words)


def normalize_location(location: str, country: str = "") -> str:
    """First place name only, so 'Lahore, Punjab, Pakistan' == 'Lahore, PK'.

    Any remote-style location collapses to 'remote'. An empty location falls
    back to the country code, then ''.
    """
    raw = _ascii_fold(location)
    folded = _clean_words(raw)
    if not folded:
        return _clean_words(_ascii_fold(country))
    if folded in _REMOTE_LOCATIONS or folded.split()[0] in _REMOTE_LOCATIONS:
        return "remote"
    first = re.split(r"[,/|;]| - ", raw, maxsplit=1)[0]
    return _clean_words(first) or folded


def _seniority(title_key: str) -> frozenset[str]:
    return frozenset(w for w in title_key.split() if w in _SENIORITY_WORDS)


def _numbers(title_key: str) -> frozenset[str]:
    return frozenset(re.findall(r"\d+", title_key))


def _sha(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DedupKeys:
    title_key: str
    company_key: str
    location_key: str
    fingerprint: str
    block: str

    @property
    def usable(self) -> bool:
        # Without a company or title there is nothing reliable to match on.
        return bool(self.title_key and self.company_key)


def compute_keys(title: str, company: str, location: str, country: str = "") -> DedupKeys:
    t = normalize_title(title)
    c = normalize_company(company)
    loc = normalize_location(location, country)
    return DedupKeys(t, c, loc, _sha(t, c, loc), _sha(c, loc))


def title_similarity(a: str, b: str) -> float:
    """Best of character ratio and word-order-insensitive ratio, in [0, 1].
    Returns 0 when the seniority words or the numbers in both titles differ
    (Senior vs Junior Engineer, Grade 9-12 vs Grade K-1)."""
    if not a or not b:
        return 0.0
    if _seniority(a) != _seniority(b):
        return 0.0
    # 'Social Worker Gr. 9-12' vs 'Gr. K0-1': numbers on both sides that
    # disagree mean different requisitions, however similar the text.
    nums_a, nums_b = _numbers(a), _numbers(b)
    if nums_a and nums_b and nums_a != nums_b:
        return 0.0
    if a == b:
        return 1.0
    direct = SequenceMatcher(None, a, b).ratio()
    sorted_ratio = SequenceMatcher(None, " ".join(sorted(a.split())), " ".join(sorted(b.split()))).ratio()
    return max(direct, sorted_ratio)


# ─── Schema ───────────────────────────────────────────────────────────────────

_COLUMNS = {
    "dedup_fingerprint": "dedup_fingerprint TEXT",
    "dedup_block": "dedup_block TEXT",
    "canonical_job_id": "canonical_job_id INTEGER",
    "dedup_match": "dedup_match TEXT",          # 'exact' | 'fuzzy'
    "dedup_score": "dedup_score REAL",
}


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Additive migration: new nullable columns, indexes and a view.
    Safe to run on every startup; never touches existing values."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    for name, sql in _COLUMNS.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {sql}")
            logger.info("[cross_source_dedup] Added column jobs.%s", name)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_dedup_fingerprint ON jobs(dedup_fingerprint)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_dedup_block ON jobs(dedup_block)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_canonical_job_id ON jobs(canonical_job_id)")
    conn.execute("DROP VIEW IF EXISTS unique_jobs")
    conn.execute(
        "CREATE VIEW unique_jobs AS SELECT * FROM jobs"
        " WHERE canonical_job_id IS NULL AND listing_status != 'hidden'"
    )


# ─── Matching ─────────────────────────────────────────────────────────────────

def _as_date(value) -> Optional[date]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(str(value)[:19]).date()
    except ValueError:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None


def _row_date(row: sqlite3.Row) -> Optional[date]:
    return _as_date(row["posted_date"]) or _as_date(row["first_seen_at"])


def _within_window(a: Optional[date], b: Optional[date]) -> bool:
    if a is None or b is None:
        return True
    return abs((a - b).days) <= MATCH_WINDOW_DAYS


@dataclass(frozen=True)
class Match:
    canonical_job_id: int
    kind: str      # 'exact' | 'fuzzy'
    score: float


def find_canonical(
    conn: sqlite3.Connection,
    job_id: int,
    keys: DedupKeys,
    source_name: str,
    job_date: Optional[date],
) -> Optional[Match]:
    """Earliest job from another source that is the same real-world job."""
    if not keys.usable:
        return None

    exact_rows = conn.execute(
        """SELECT job_id, canonical_job_id, posted_date, first_seen_at FROM jobs
           WHERE dedup_fingerprint = ? AND job_id != ? AND source_name != ?
           ORDER BY job_id""",
        (keys.fingerprint, job_id, source_name),
    ).fetchall()
    for row in exact_rows:
        if _within_window(job_date, _row_date(row)):
            return Match(row["canonical_job_id"] or row["job_id"], "exact", 1.0)

    best: Optional[Match] = None
    block_rows = conn.execute(
        """SELECT job_id, canonical_job_id, title, posted_date, first_seen_at FROM jobs
           WHERE dedup_block = ? AND job_id != ? AND source_name != ?
           ORDER BY job_id""",
        (keys.block, job_id, source_name),
    ).fetchall()
    for row in block_rows:
        if not _within_window(job_date, _row_date(row)):
            continue
        score = title_similarity(keys.title_key, normalize_title(row["title"]))
        if score >= FUZZY_THRESHOLD and (best is None or score > best.score):
            best = Match(row["canonical_job_id"] or row["job_id"], "fuzzy", round(score, 4))
    return best


def link_job(conn: sqlite3.Connection, job_id: int) -> Optional[Match]:
    """Compute keys for one stored job and link it to its canonical copy.

    Runs on the caller's connection/transaction (upsert_job's fresh-insert
    branch and the backfill script). Never raises into the caller: a dedup
    failure must not lose the insert.
    """
    try:
        row = conn.execute(
            """SELECT job_id, source_name, title, company, location, country,
                      posted_date, first_seen_at
               FROM jobs WHERE job_id = ?""",
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        keys = compute_keys(row["title"], row["company"], row["location"], row["country"])
        match = find_canonical(conn, job_id, keys, row["source_name"], _row_date(row))
        conn.execute(
            """UPDATE jobs SET dedup_fingerprint = ?, dedup_block = ?,
                   canonical_job_id = ?, dedup_match = ?, dedup_score = ?
               WHERE job_id = ?""",
            (
                keys.fingerprint, keys.block,
                match.canonical_job_id if match else None,
                match.kind if match else None,
                match.score if match else None,
                job_id,
            ),
        )
        if match:
            logger.info(
                "[cross_source_dedup] job %s (%s) -> canonical %s [%s %.2f]",
                job_id, row["source_name"], match.canonical_job_id, match.kind, match.score,
            )
        return match
    except sqlite3.Error as exc:
        logger.warning("[cross_source_dedup] Could not link job %s: %s", job_id, exc)
        return None


def backfill(conn: sqlite3.Connection, relink: bool = False) -> dict:
    """Fingerprint and link existing rows, oldest first, so the earliest copy
    of each job becomes canonical. relink=True recomputes every row (use
    after changing the normalization rules); otherwise only rows with no
    fingerprint yet are processed."""
    ensure_schema(conn)
    if relink:
        conn.execute(
            "UPDATE jobs SET dedup_fingerprint = NULL, dedup_block = NULL,"
            " canonical_job_id = NULL, dedup_match = NULL, dedup_score = NULL"
        )
    ids = [r[0] for r in conn.execute(
        "SELECT job_id FROM jobs WHERE dedup_fingerprint IS NULL ORDER BY job_id"
    ).fetchall()]
    stats = {"processed": 0, "exact": 0, "fuzzy": 0}
    for job_id in ids:
        match = link_job(conn, job_id)
        stats["processed"] += 1
        if match:
            stats[match.kind] += 1
    return stats
