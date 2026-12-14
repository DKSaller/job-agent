import html
import re
import time
from datetime import datetime, timezone

import pandas as pd
import requests
from bs4 import BeautifulSoup

GREENHOUSE_LIST = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
GREENHOUSE_JOB = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{job_id}"
LEVER_HOSTS = ("https://api.lever.co", "https://api.eu.lever.co")
HEADERS = {"User-Agent": "job-agent/1.0 (personal job-search tool)"}
NAN = float("nan")


def _get_json(url, params=None, retries=3):
    """GET a public JSON endpoint. Returns (status, data); data is None on failure."""
    status = 0
    for attempt in range(retries):
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=30)
        except requests.RequestException:
            status = 0
        else:
            status = resp.status_code
            if status == 200:
                try:
                    return status, resp.json()
                except ValueError:
                    return status, None
            if status not in (429, 500, 502, 503, 504):
                return status, None
        time.sleep(2 ** attempt)
    return status, None


def _html_to_text(raw):
    """Greenhouse sends HTML with its tags escaped as entities: unescape, then strip tags."""
    text = raw or ""
    for _ in range(2):
        if "&lt;" in text or "&gt;" in text:
            text = html.unescape(text)
    text = BeautifulSoup(text, "html.parser").get_text("\n")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _row(source, raw_id, slug, title, company, location, description, url,
         date_posted, workplace=""):
    """One job in the same shape the Adzuna fetcher produces."""
    return {
        "job_id": f"{source}-{raw_id}",
        "raw_id": str(raw_id),
        "board_slug": slug,
        "title": title or "",
        "company": company or slug.replace("-", " ").title(),
        "location": location or "",
        "state": "",
        "search_type": "board",
        "workplace": workplace or "",
        "description": description,
        "url": url or "",
        "date_posted": date_posted or "",
        "salary_min": NAN,
        "salary_max": NAN,
        "source": source,
    }


def _greenhouse_row(job, slug):
    return _row(
        "greenhouse", job.get("id"), slug, job.get("title"), job.get("company_name"),
        (job.get("location") or {}).get("name"), "", job.get("absolute_url"),
        job.get("first_published") or job.get("updated_at"),
    )


def _lever_row(posting, slug):
    parts = [posting.get("descriptionPlain") or ""]
    for item in posting.get("lists") or []:
        parts.append(f"{item.get('text', '')}\n{_html_to_text(item.get('content'))}")
    parts.append(posting.get("additionalPlain") or "")
    description = "\n\n".join(p.strip() for p in parts if p and p.strip())

    created = posting.get("createdAt")
    date_posted = ""
    if isinstance(created, (int, float)):
        date_posted = datetime.fromtimestamp(created / 1000, tz=timezone.utc).isoformat()

    workplace = posting.get("workplaceType") or ""
    if workplace == "unspecified":
        workplace = ""

    return _row(
        "lever", posting.get("id"), slug, posting.get("text"), None,
        (posting.get("categories") or {}).get("location"), description,
        posting.get("hostedUrl"), date_posted, workplace,
    )


def _fetch_greenhouse(slug):
    status, data = _get_json(GREENHOUSE_LIST.format(slug=slug))
    if not isinstance(data, dict):
        return None, f"HTTP {status}"
    return [_greenhouse_row(j, slug) for j in data.get("jobs", [])], "ok"


def _fetch_lever(slug):
    status = 0
    for host in LEVER_HOSTS:  # some companies are hosted in the EU region
        status, data = _get_json(f"{host}/v0/postings/{slug}", params={"mode": "json"})
        if isinstance(data, list) and data:
            return [_lever_row(p, slug) for p in data], "ok"
    return None, f"no postings found (HTTP {status}); check the slug"


def filter_recent(df, max_age_days):
    """Keep jobs posted within the window. Jobs with an unknown date are kept."""
    if df.empty:
        return df
    posted = pd.to_datetime(df["date_posted"], utc=True, errors="coerce", format="ISO8601")
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=max_age_days)
    return df[posted.isna() | (posted >= cutoff)].reset_index(drop=True)


def fetch_board_jobs(cfg):
    """Fetch open jobs from every configured Greenhouse and Lever board."""
    bcfg = cfg.get("boards", {})
    if not bcfg.get("enabled", False):
        return pd.DataFrame()

    rows = []
    for fetcher, key in ((_fetch_greenhouse, "greenhouse"), (_fetch_lever, "lever")):
        for slug in bcfg.get(key, []):
            found, note = fetcher(slug)
            if found is None:
                print(f"{key.title()} board '{slug}' skipped: {note}")
            else:
                print(f"{key.title()} board '{slug}': {len(found)} open jobs")
                rows.extend(found)
            time.sleep(1)

    return filter_recent(pd.DataFrame(rows), bcfg.get("max_age_days", 7))


def fill_descriptions(df, max_fetches=40):
    """Fetch full text for Greenhouse jobs, whose listings don't include it.

    Lever listings already carry the full text. Jobs whose text can't be
    fetched are dropped here and get retried on the next run.
    """
    if df.empty:
        return df
    df = df.copy()
    fetched = 0
    for idx, row in df.iterrows():
        if row["source"] != "greenhouse" or row["description"]:
            continue
        if fetched >= max_fetches:
            break
        fetched += 1
        _, data = _get_json(
            GREENHOUSE_JOB.format(slug=row["board_slug"], job_id=row["raw_id"])
        )
        if isinstance(data, dict):
            df.at[idx, "description"] = _html_to_text(data.get("content"))
        time.sleep(0.5)
    keep = df["description"].fillna("").str.len() > 0
    return df[keep].reset_index(drop=True)


if __name__ == "__main__":
    from src.config import load_config

    cfg = load_config()
    listings = fetch_board_jobs(cfg)
    print(f"\n{len(listings)} recent listings across all boards.")
    if not listings.empty:
        print(listings[["title", "company", "location", "workplace"]].head(20).to_string())