import os
import re
import time

import pandas as pd
import requests
from dotenv import load_dotenv

from src.config import load_config

load_dotenv()

BASE_URL = "https://api.adzuna.com/v1/api/jobs/us/search/1"
MILES_TO_KM = 1.609

REMOTE_PATTERN = r"\b(?:remote(?:ly)?|work from home|work-from-home|telecommut\w*|wfh)\b"
IN_PERSON_PATTERN = r"\b(?:hybrid|on-?site|on site|in-?office|in office|office-based)\b"


def _search_adzuna(what, where=None, distance_km=None, max_days=7, remote_only=False):
    """Run one Adzuna search with retries and return the raw list of results."""
    params = {
        "app_id": os.getenv("ADZUNA_APP_ID"),
        "app_key": os.getenv("ADZUNA_APP_KEY"),
        "results_per_page": 50,
        "what": what,
        "max_days_old": max_days,
        "sort_by": "date",
        "content-type": "application/json",
    }
    if where:
        params["where"] = where
    if distance_km:
        params["distance"] = int(distance_km)
    if remote_only:
        params["what_and"] = "remote"

    last_error = "unknown error"
    for attempt in range(4):
        try:
            resp = requests.get(BASE_URL, params=params, timeout=30)
        except requests.RequestException as e:
            last_error = type(e).__name__
        else:
            if resp.status_code == 200:
                return resp.json().get("results", [])
            last_error = f"HTTP {resp.status_code}"
            if resp.status_code not in (429, 500, 502, 503, 504):
                break  # retrying won't help (bad key, bad request)
        time.sleep(2 ** attempt)

    # Deliberately omit the URL: it contains the API key
    raise requests.RequestException(f"Adzuna request failed: {last_error}")


def _normalize(raw_job, search_type, source="adzuna"):
    """Convert one Adzuna result into our standard job format."""
    location = raw_job.get("location") or {}
    area = location.get("area") or []
    return {
        "job_id": f"{source}-{raw_job.get('id')}",
        "title": raw_job.get("title", ""),
        "company": (raw_job.get("company") or {}).get("display_name", ""),
        "location": location.get("display_name", ""),
        "state": area[1] if len(area) > 1 else "",
        "search_type": search_type,
        "description": raw_job.get("description", ""),
        "url": raw_job.get("redirect_url", ""),
        "date_posted": raw_job.get("created", ""),
        "salary_min": raw_job.get("salary_min"),
        "salary_max": raw_job.get("salary_max"),
        "source": source,
    }


def fetch_jobs(cfg):
    """Fetch jobs for every configured title, local and remote, as a DataFrame."""
    search = cfg["search"]
    loc = cfg["location"]
    titles = search["primary_titles"] + search["adjacent_titles"]
    max_days = search["max_posting_age_days"]
    distance_km = loc["commute_radius_miles"] * MILES_TO_KM

    rows = []
    for title in titles:
        # Local search around home city
        try:
            for r in _search_adzuna(title, loc["home_city"], distance_km, max_days):
                rows.append(_normalize(r, "local"))
        except requests.RequestException as e:
            print(f"Local search failed for '{title}': {e}")
        time.sleep(1)

        # Remote search
        if loc["allow_remote"]:
            try:
                for r in _search_adzuna(title, max_days=max_days, remote_only=True):
                    rows.append(_normalize(r, "remote"))
            except requests.RequestException as e:
                print(f"Remote search failed for '{title}': {e}")
            time.sleep(1)

    df = pd.DataFrame(rows)
    if df.empty:
        return df
    # "local" sorts before "remote", and drop_duplicates keeps the first copy,
    # so a job found by both searches is treated as local.
    df = df.sort_values("search_type", kind="stable")
    return df.drop_duplicates(subset="job_id").reset_index(drop=True)


def apply_basic_filters(df, cfg):
    """Cheap filters (no LLM): excluded title words and salary floor."""
    if df.empty:
        return df

    # Drop titles containing excluded keywords
    for word in cfg["search"]["exclude_title_keywords"]:
        df = df[~df["title"].str.contains(rf"\b{word}\b", case=False, regex=True)]

    # Salary floor: keep jobs with no salary info if config says "include"
    floor = cfg["compensation"]["min_salary"]
    has_salary = df["salary_max"].notna()
    meets_floor = df["salary_max"] >= floor
    if cfg["compensation"]["if_salary_missing"] == "include":
        df = df[~has_salary | meets_floor]
    else:
        df = df[has_salary & meets_floor]

    return df.reset_index(drop=True)


def apply_title_filter(df, cfg):
    """Keep titles with an analyst-type word; drop developer or off-domain titles."""
    if df.empty:
        return df, df

    search = cfg["search"]
    include = search.get("title_must_include_any", [])
    exclude = search.get("title_exclude_any", [])

    def pattern(words):
        return r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b"

    keep = pd.Series(True, index=df.index)
    if include:
        keep &= df["title"].str.contains(pattern(include), case=False, regex=True)
    if exclude:
        keep &= ~df["title"].str.contains(pattern(exclude), case=False, regex=True)

    return df[keep].reset_index(drop=True), df[~keep].reset_index(drop=True)


def apply_location_filter(df, cfg):
    """Keep jobs near home; keep out-of-area jobs only if clearly fully remote.

    Returns (kept, dropped) so you can audit what was removed.
    """
    if df.empty:
        return df, df

    loc = cfg["location"]
    home_state = str(loc.get("home_state", "")).lower()
    city = str(loc.get("home_city", "")).split(",")[0].strip().lower()
    local_words = [w.lower() for w in loc.get("local_keywords", [city]) if w]

    state = df["state"].fillna("").str.lower()
    place = df["location"].fillna("").str.lower()
    if "workplace" in df.columns:
        workplace = df["workplace"].fillna("").str.lower()
    else:
        workplace = pd.Series("", index=df.index)

    # Adzuna: found by the local search, in the home state (or state unknown).
    # Company boards: the location text names the home city or a nearby town.
    adzuna_local = (df["search_type"] == "local") & ((state == "") | (state == home_state))
    board_local = (df["search_type"] == "board") & place.apply(
        lambda p: any(w in p for w in local_words)
    )
    is_local = adzuna_local | board_local

    # Everything else must be clearly fully remote. An explicit workplace type
    # from the job board wins; otherwise fall back to keywords in the text.
    text = df["title"].fillna("") + " " + df["location"].fillna("") + " " + df["description"].fillna("")
    mentions_remote = text.str.contains(REMOTE_PATTERN, case=False, regex=True)
    mentions_in_person = text.str.contains(IN_PERSON_PATTERN, case=False, regex=True)
    explicit = workplace.isin(["remote", "hybrid", "on-site", "onsite"])
    fully_remote = (workplace == "remote") | (~explicit & mentions_remote & ~mentions_in_person)

    keep = is_local.copy()
    if loc.get("allow_remote", True):
        keep |= fully_remote

    return df[keep].reset_index(drop=True), df[~keep].reset_index(drop=True)


if __name__ == "__main__":
    cfg = load_config()
    raw = fetch_jobs(cfg)
    print(f"Fetched {len(raw)} unique jobs.")

    filtered = apply_basic_filters(raw, cfg)
    print(f"{len(filtered)} remain after basic filters.")

    kept, dropped = apply_title_filter(filtered, cfg)
    print(f"{len(kept)} remain after title filter ({len(dropped)} dropped).")

    located, off_area = apply_location_filter(kept, cfg)
    print(f"{len(located)} remain after location filter ({len(off_area)} dropped).\n")

    print("--- DROPPED by location (check for good jobs lost) ---")
    print(off_area[["title", "company", "location", "state"]].head(25).to_string())
    print("\n--- KEPT by location ---")
    print(located[["title", "company", "location", "search_type"]].head(25).to_string())