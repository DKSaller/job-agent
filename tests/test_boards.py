import pandas as pd

from src import fetch_boards
from src.fetch_boards import (
    _greenhouse_row,
    _html_to_text,
    _lever_row,
    fill_descriptions,
    filter_recent,
)


def test_html_to_text_unescapes_greenhouse_content():
    raw = "&lt;p&gt;Build dashboards &amp;amp; reports.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;SQL&lt;/li&gt;&lt;/ul&gt;"
    text = _html_to_text(raw)
    assert "Build dashboards & reports." in text
    assert "SQL" in text
    assert "<p>" not in text


def test_greenhouse_row_maps_fields():
    job = {
        "id": 123,
        "title": "Data Analyst",
        "company_name": "Acme",
        "location": {"name": "Remote - US"},
        "absolute_url": "https://boards.greenhouse.io/acme/jobs/123",
        "updated_at": "2026-12-01T10:00:00-05:00",
    }
    row = _greenhouse_row(job, "acme")
    assert row["job_id"] == "greenhouse-123"
    assert row["raw_id"] == "123"
    assert row["board_slug"] == "acme"
    assert row["company"] == "Acme"
    assert row["location"] == "Remote - US"
    assert row["search_type"] == "board"


def test_lever_row_maps_fields_and_workplace():
    posting = {
        "id": "abc",
        "text": "Data Analyst",
        "hostedUrl": "https://jobs.lever.co/acme/abc",
        "workplaceType": "remote",
        "createdAt": 1796000000000,
        "categories": {"location": "Remote - US"},
        "descriptionPlain": "Analyze data.",
        "lists": [{"text": "Requirements", "content": "<li>SQL</li>"}],
        "additionalPlain": "Great benefits.",
    }
    row = _lever_row(posting, "acme-corp")
    assert row["job_id"] == "lever-abc"
    assert row["workplace"] == "remote"
    assert row["company"] == "Acme Corp"
    assert "Analyze data." in row["description"]
    assert "SQL" in row["description"]
    assert row["date_posted"].startswith("20")


def test_lever_unspecified_workplace_becomes_blank():
    row = _lever_row({"id": "x", "text": "Analyst", "workplaceType": "unspecified"}, "acme")
    assert row["workplace"] == ""


def test_filter_recent_drops_old_jobs_and_keeps_unknown_dates():
    now = pd.Timestamp.now(tz="UTC")
    df = pd.DataFrame({"date_posted": [
        (now - pd.Timedelta(days=1)).isoformat(),
        (now - pd.Timedelta(days=30)).isoformat(),
        "",
    ]})
    assert len(filter_recent(df, 7)) == 2


def test_fill_descriptions_fetches_only_greenhouse_and_drops_failures(monkeypatch):
    calls = []

    def fake_get_json(url, params=None, retries=3):
        calls.append(url)
        if url.endswith("/jobs/1"):
            return 200, {"content": "&lt;p&gt;Full text&lt;/p&gt;"}
        return 404, None

    monkeypatch.setattr(fetch_boards, "_get_json", fake_get_json)
    monkeypatch.setattr(fetch_boards.time, "sleep", lambda s: None)

    df = pd.DataFrame([
        {"source": "greenhouse", "board_slug": "acme", "raw_id": 1, "description": ""},
        {"source": "greenhouse", "board_slug": "acme", "raw_id": 2, "description": ""},
        {"source": "lever", "board_slug": "acme", "raw_id": "x", "description": "Already full"},
    ])
    out = fill_descriptions(df, max_fetches=10)

    assert len(calls) == 2
    assert sorted(out["description"]) == ["Already full", "Full text"]