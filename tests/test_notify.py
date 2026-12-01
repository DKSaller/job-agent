import pandas as pd

from src.notify import _safe_url, build_digest


def test_safe_url_blocks_non_http_links():
    assert _safe_url("https://example.com/job") == "https://example.com/job"
    assert _safe_url("javascript:alert(1)") == ""
    assert _safe_url(None) == ""


def test_digest_escapes_html_in_job_text():
    df = pd.DataFrame([{
        "title": "<script>alert(1)</script>",
        "company": "Acme & Co",
        "location": "Nashville",
        "url": "https://example.com",
        "fit_score": 80,
        "reason": "Good fit.",
        "matching_skills": ["SQL"],
        "gaps": ["Tableau"],
        "salary_min": None,
        "salary_max": None,
    }])
    subject, text, html = build_digest(df)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "1 matches" in subject