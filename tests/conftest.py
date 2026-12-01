import pandas as pd
import pytest


@pytest.fixture
def cfg():
    """A small fake config, so tests never depend on your real settings."""
    return {
        "search": {
            "exclude_title_keywords": ["Senior", "Director", "Lead"],
            "title_must_include_any": ["Analyst", "Analytics", "Data"],
            "title_exclude_any": ["Developer", "Engineer"],
            "max_years_required": 5,
        },
        "location": {
            "home_city": "Nashville, TN",
            "home_state": "Tennessee",
            "allow_remote": True,
        },
        "compensation": {"min_salary": 55000, "if_salary_missing": "include"},
        "skills": {"must_have": ["SQL"], "nice_to_have": ["Python"]},
        "deal_breakers": ["commission only"],
        "digest": {"max_jobs": 10, "min_fit_score": 55},
    }


@pytest.fixture
def make_jobs():
    """Build a DataFrame of fake jobs. Each argument is a dict of overrides."""

    def _make(*rows):
        defaults = {
            "title": "Data Analyst",
            "company": "Acme",
            "location": "Nashville, Davidson County",
            "state": "Tennessee",
            "search_type": "local",
            "description": "Analyze data with SQL.",
            "url": "https://example.com/job",
            "date_posted": "2026-12-01T00:00:00Z",
            "salary_min": None,
            "salary_max": None,
            "source": "adzuna",
        }
        data = [
            {**defaults, "job_id": f"adzuna-{i}", **row}
            for i, row in enumerate(rows)
        ]
        return pd.DataFrame(data)

    return _make