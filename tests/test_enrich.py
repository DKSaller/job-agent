from src.enrich import DEFAULT_SKIP, _extract_text, fetch_full_description


def test_extracts_description_from_json_ld():
    html = """<html><head><script type="application/ld+json">
    {"@type": "JobPosting",
     "description": "<p>Build dashboards.</p><ul><li>SQL required</li></ul>"}
    </script></head><body><nav>Menu</nav></body></html>"""
    text = _extract_text(html)
    assert "Build dashboards." in text
    assert "SQL required" in text
    assert "Menu" not in text


def test_falls_back_to_page_text_and_drops_navigation():
    html = (
        "<html><body><nav>Home Jobs</nav>"
        "<main><h1>Data Analyst</h1><p>Requires SQL.</p></main>"
        "<footer>Cookies</footer></body></html>"
    )
    text = _extract_text(html)
    assert "Requires SQL." in text
    assert "Home Jobs" not in text
    assert "Cookies" not in text


def test_skip_domains_are_never_fetched():
    text, reason = fetch_full_description("https://www.linkedin.com/jobs/view/123", DEFAULT_SKIP)
    assert text is None
    assert "skipped domain" in reason


def test_private_addresses_are_refused():
    text, reason = fetch_full_description("http://169.254.169.254/latest/meta-data/", ())
    assert text is None
    assert reason == "non-public host"


def test_non_http_urls_are_refused():
    text, _ = fetch_full_description("file:///etc/passwd", ())
    assert text is None