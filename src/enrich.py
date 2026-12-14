import ipaddress
import json
import re
import socket
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import pandas as pd
import requests
from anthropic import Anthropic
from bs4 import BeautifulSoup

from src.scorer import score_one

USER_AGENT = "job-agent/1.0 (personal job-search tool)"
DEFAULT_SKIP = ("linkedin.com", "indeed.com", "glassdoor.com")
MAX_BYTES = 1_500_000
MAX_REDIRECTS = 5
MAX_TEXT_CHARS = 10_000
MIN_CHARS = 400
REDIRECT_CODES = (301, 302, 303, 307, 308)

_robots_cache = {}


def _is_public_host(host):
    """Reject hosts that resolve to private, loopback, or link-local addresses."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        try:
            if not ipaddress.ip_address(info[4][0]).is_global:
                return False
        except ValueError:
            return False
    return True


def _fetch(url, skip_domains, check_robots=True):
    """GET a page, following redirects by hand so every hop is checked.

    Returns (status, body, reason, final_url). status is None when the page
    was never requested or the request failed.
    """
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or not host:
            return None, "", "unsupported URL", url
        if any(host == d or host.endswith("." + d) for d in skip_domains):
            return None, "", f"skipped domain ({host})", url
        if not _is_public_host(host):
            return None, "", "non-public host", url
        if check_robots and not _allowed_by_robots(url):
            return None, "", f"robots.txt disallows ({host})", url

        try:
            resp = requests.get(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml",
                },
                timeout=15,
                allow_redirects=False,
                stream=True,
            )
        except requests.RequestException as e:
            return None, "", type(e).__name__, url

        location = resp.headers.get("Location")
        if resp.status_code in REDIRECT_CODES and location:
            resp.close()
            url = urljoin(url, location)
            continue

        chunks, size = [], 0
        try:
            for chunk in resp.iter_content(65536):
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_BYTES:
                    break
        except requests.RequestException as e:
            resp.close()
            return None, "", type(e).__name__, url
        resp.close()
        body = b"".join(chunks).decode("utf-8", errors="replace")
        return resp.status_code, body, "ok", url

    return None, "", "too many redirects", url


def _allowed_by_robots(url):
    """Check the site's robots.txt (cached per site for this run)."""
    parts = urlparse(url)
    root = f"{parts.scheme}://{parts.netloc}"
    if root not in _robots_cache:
        status, body, _, _ = _fetch(f"{root}/robots.txt", (), check_robots=False)
        parser = RobotFileParser()
        if status == 200:
            parser.parse(body.splitlines())
        elif status is not None and 400 <= status < 500:
            parser.allow_all = True  # no robots.txt means no restrictions
        else:
            parser = None  # couldn't tell, so stay out
        _robots_cache[root] = parser
    parser = _robots_cache[root]
    return parser is not None and parser.can_fetch(USER_AGENT, url)


def _iter_json(node):
    """Walk parsed JSON-LD, including @graph lists."""
    if isinstance(node, dict):
        yield node
        yield from _iter_json(node.get("@graph", []))
    elif isinstance(node, list):
        for item in node:
            yield from _iter_json(item)


def _clean(text):
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _extract_text(html):
    """Pull the job description out of a page.

    Prefers the JobPosting data many career sites embed for search engines,
    then falls back to the visible text of the page's main content.
    """
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (ValueError, TypeError):
            continue
        for item in _iter_json(data):
            kind = item.get("@type")
            is_job = kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind)
            if is_job and item.get("description"):
                description = BeautifulSoup(str(item["description"]), "html.parser")
                return _clean(description.get_text("\n"))

    for tag in soup(["script", "style", "nav", "header", "footer", "noscript", "form", "svg"]):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    return _clean(main.get_text("\n"))


def fetch_full_description(url, skip_domains=DEFAULT_SKIP):
    """Return (text, reason). text is None when no usable page text was found."""
    status, body, reason, final_url = _fetch(str(url), skip_domains)
    if status is None:
        return None, reason
    host = urlparse(final_url).hostname
    if status != 200:
        return None, f"HTTP {status} ({host})"
    text = _extract_text(body)
    if len(text) < MIN_CHARS:
        return None, f"page text too short ({host}); likely needs JavaScript or a login"
    return text[:MAX_TEXT_CHARS], f"ok ({host})"


def enrich_scored(scored, resume_text, cfg):
    """Re-score promising jobs on the full posting text, when it can be fetched.

    `scored` must be the sorted DataFrame returned by score_jobs. Jobs whose
    page can't be fetched keep their original score.
    """
    ecfg = cfg.get("enrichment", {})
    if scored.empty or not ecfg.get("enabled", False):
        return scored

    min_score = ecfg.get("min_score", 45)
    max_per_run = ecfg.get("max_per_run", 15)
    skip = tuple(ecfg.get("skip_domains", DEFAULT_SKIP))
    model = cfg.get("scoring", {}).get("model", "claude-haiku-5-5")

    client = Anthropic()
    rows = []
    attempted = 0
    for _, job in scored.iterrows():
        row = job.to_dict()
        if row["fit_score"] >= min_score and attempted < max_per_run:
            attempted += 1
            text, reason = fetch_full_description(row["url"], skip)
            time.sleep(1)
            if text is None:
                print(f"  No full text for '{row['title']}': {reason}")
            elif len(text) < 1.3 * len(str(row["description"])):
                print(f"  Page for '{row['title']}' adds nothing beyond the snippet")
            else:
                result = score_one(client, model, resume_text, {**row, "description": text}, cfg)
                if result is not None:
                    old = row["fit_score"]
                    row.update(result.model_dump())
                    row["reason"] = f"{result.reason} (Re-scored on the full posting.)"
                    print(f"  Re-scored '{row['title']}': {old} -> {row['fit_score']}")
        rows.append(row)

    out = pd.DataFrame(rows)
    return out.sort_values("fit_score", ascending=False).reset_index(drop=True)


if __name__ == "__main__":
    # Diagnostic: try the fetcher on recent jobs already in your local database.
    import sqlite3

    from src.config import load_config
    from src.store import DB_PATH

    cfg = load_config()
    skip = tuple(cfg.get("enrichment", {}).get("skip_domains", DEFAULT_SKIP))
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        "SELECT title, company, url FROM jobs WHERE fit_score >= 45 "
        "ORDER BY first_seen DESC LIMIT 12"
    ).fetchall()
    conn.close()

    usable = 0
    for title, company, url in rows:
        text, reason = fetch_full_description(url, skip)
        usable += text is not None
        label = "OK  " if text else "FAIL"
        extra = f", {len(text)} chars" if text else ""
        print(f"[{label}] {title} @ {company}\n       {reason}{extra}")
        time.sleep(1)
    print(f"\n{usable}/{len(rows)} pages gave usable full text.")