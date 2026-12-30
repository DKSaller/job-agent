import sqlite3

import pytest

from src import track


def test_read_decisions_latest_row_wins(tmp_path):
    path = tmp_path / "decisions.csv"
    path.write_text(
        "job_id,status,decided_at,note\n"
        "a,applied,2026-12-10T09:00:00+00:00,\n"
        "a,interview,2026-12-12T09:00:00+00:00,phone screen\n",
        encoding="utf-8",
    )
    latest = track._read_decisions(path)
    assert latest["a"]["status"] == "interview"
    assert latest["a"]["note"] == "phone screen"


def test_read_decisions_missing_file_is_empty(tmp_path):
    assert track._read_decisions(tmp_path / "nope.csv") == {}


def test_append_decision_writes_header_once(tmp_path):
    path = tmp_path / "decisions.csv"
    track._append_decision(path, "a", "applied")
    track._append_decision(path, "b", "skipped", "not a fit")
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert lines[0] == "job_id,status,decided_at,note"
    assert len(lines) == 3
    assert track._read_decisions(path)["b"]["note"] == "not a fit"


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute(
        "CREATE TABLE jobs (job_id TEXT, title TEXT, company TEXT, status TEXT, "
        "fit_score INTEGER, sent_at TEXT, url TEXT)"
    )
    c.executemany(
        "INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("a", "Data Analyst", "Acme Corp", "sent", 70, "2026-12-10T06:00:00+00:00", "https://x"),
            ("b", "BI Analyst", "Globex", "sent", 60, "2026-12-09T06:00:00+00:00", "https://y"),
            ("c", "Data Analyst", "Acme Labs", "new", 80, None, "https://z"),
        ],
    )
    yield c
    c.close()


def test_find_jobs_matches_case_insensitively_and_only_sent_jobs(conn):
    rows = track._find_jobs(conn, "acme")
    assert [r[0] for r in rows] == ["a"]  # job c was never sent


def test_find_jobs_treats_wildcards_literally(conn):
    assert track._find_jobs(conn, "%") == []