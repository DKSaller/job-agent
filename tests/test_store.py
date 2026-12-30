import sqlite3
import pandas as pd
import pytest

from src import store


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    """Point the store at a throwaway database for every test in this file."""
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "test.sqlite")


def scored_row(job_id, score=80, rec=True):
    return {
        "job_id": job_id,
        "title": "Data Analyst",
        "company": "Acme",
        "location": "Nashville",
        "url": "https://example.com",
        "date_posted": "2026-12-01",
        "source": "adzuna",
        "salary_min": None,
        "salary_max": None,
        "fit_score": score,
        "apply_recommendation": rec,
        "matching_skills": ["SQL"],
        "gaps": ["Tableau"],
        "reason": "Good fit.",
    }


def test_saving_twice_does_not_duplicate_and_unseen_filter_works():
    df = pd.DataFrame([scored_row("a"), scored_row("b")])
    assert store.save_scored(df) == 2
    assert store.save_scored(df) == 0

    candidates = pd.DataFrame([{"job_id": "a"}, {"job_id": "c"}])
    assert list(store.filter_unseen(candidates)["job_id"]) == ["c"]


def test_get_unsent_respects_threshold_and_recommendation():
    store.save_scored(pd.DataFrame([
        scored_row("high", 90),
        scored_row("mid", 56),
        scored_row("low", 40),
        scored_row("rejected", 95, rec=False),
    ]))
    top = store.get_unsent(min_score=55, limit=10)
    assert list(top["job_id"]) == ["high", "mid"]
    assert top.iloc[0]["matching_skills"] == ["SQL"]


def test_sent_jobs_are_not_returned_again():
    store.save_scored(pd.DataFrame([scored_row("a"), scored_row("b")]))
    store.set_status(["a"], "sent")
    assert list(store.get_unsent(min_score=55, limit=10)["job_id"]) == ["b"]



def test_apply_decisions_updates_status_and_latest_row_wins(tmp_path):
    store.save_scored(pd.DataFrame([scored_row("a"), scored_row("b")]))
    path = tmp_path / "decisions.csv"
    path.write_text(
        "job_id,status,decided_at,note\n"
        "a,applied,2026-12-10T09:00:00+00:00,sent resume\n"
        "a,interview,2026-12-12T09:00:00+00:00,\n"
        "ghost,applied,2026-12-10T09:00:00+00:00,\n"
        "b,not-a-status,2026-12-10T09:00:00+00:00,\n",
        encoding="utf-8",
    )
    assert store.apply_decisions(path) == 2

    conn = sqlite3.connect(store.DB_PATH)
    rows = conn.execute("SELECT job_id, status, note FROM jobs ORDER BY job_id").fetchall()
    conn.close()
    assert rows == [("a", "interview", None), ("b", "new", None)]


def test_skipped_jobs_never_reach_the_digest(tmp_path):
    store.save_scored(pd.DataFrame([scored_row("a"), scored_row("b")]))
    path = tmp_path / "decisions.csv"
    path.write_text(
        "job_id,status,decided_at,note\na,skipped,2026-12-10T09:00:00+00:00,\n",
        encoding="utf-8",
    )
    store.apply_decisions(path)
    assert list(store.get_unsent(min_score=55, limit=10)["job_id"]) == ["b"]


def test_old_database_gets_the_new_columns():
    conn = sqlite3.connect(store.DB_PATH)
    conn.execute("CREATE TABLE jobs (job_id TEXT PRIMARY KEY, title TEXT, status TEXT)")
    conn.commit()
    conn.close()

    store.get_seen_ids()  # opens the database through the migration

    conn = sqlite3.connect(store.DB_PATH)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
    conn.close()
    assert {"decided_at", "note"} <= columns



def test_feedback_examples_split_applied_and_skipped_newest_first(tmp_path):
    store.save_scored(pd.DataFrame([scored_row(x) for x in "abcd"]))
    path = tmp_path / "decisions.csv"
    path.write_text(
        "job_id,status,decided_at,note\n"
        "a,applied,2026-12-01T09:00:00+00:00,\n"
        "b,skipped,2026-12-02T09:00:00+00:00,too senior\n"
        "c,skipped,2026-12-03T09:00:00+00:00,wrong industry\n"
        "d,rejected,2026-12-04T09:00:00+00:00,\n",
        encoding="utf-8",
    )
    store.apply_decisions(path)
    positive, negative = store.get_feedback_examples(limit_each=5)
    assert len(positive) == 1
    assert [e["note"] for e in negative] == ["wrong industry", "too senior"]
