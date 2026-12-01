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