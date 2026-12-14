import pandas as pd

from src.fetch_jobs import (
    apply_basic_filters,
    apply_location_filter,
    apply_title_filter,
)


# ---- basic filters ----

def test_basic_filter_drops_senior_titles(cfg, make_jobs):
    df = make_jobs({"title": "Data Analyst"}, {"title": "Senior Data Analyst"})
    out = apply_basic_filters(df, cfg)
    assert list(out["title"]) == ["Data Analyst"]


def test_basic_filter_keeps_jobs_without_salary_when_configured(cfg, make_jobs):
    df = make_jobs({"salary_max": None}, {"salary_max": 40000}, {"salary_max": 90000})
    out = apply_basic_filters(df, cfg)
    assert sorted(out["job_id"]) == ["adzuna-0", "adzuna-2"]


def test_basic_filter_can_require_salary(cfg, make_jobs):
    cfg["compensation"]["if_salary_missing"] = "exclude"
    df = make_jobs({"salary_max": None}, {"salary_max": 90000})
    out = apply_basic_filters(df, cfg)
    assert list(out["job_id"]) == ["adzuna-1"]


# ---- title filter ----

def test_title_filter_requires_analyst_word_and_drops_developers(cfg, make_jobs):
    df = make_jobs(
        {"title": "Data Analyst"},
        {"title": "Palantir Foundry Engineer"},
        {"title": "Python Developer"},
        {"title": "Receptionist"},
    )
    kept, dropped = apply_title_filter(df, cfg)
    assert list(kept["title"]) == ["Data Analyst"]
    assert len(dropped) == 3


def test_title_exclude_beats_include(cfg, make_jobs):
    df = make_jobs({"title": "Data Engineer"})
    kept, dropped = apply_title_filter(df, cfg)
    assert kept.empty
    assert len(dropped) == 1


# ---- location filter ----

def test_local_job_kept_even_if_hybrid(cfg, make_jobs):
    df = make_jobs({"description": "Hybrid schedule, 3 days in office."})
    kept, _ = apply_location_filter(df, cfg)
    assert len(kept) == 1


def test_out_of_state_hybrid_job_dropped(cfg, make_jobs):
    df = make_jobs({
        "search_type": "remote",
        "state": "Massachusetts",
        "location": "Boston, Suffolk County",
        "description": "Remote-friendly hybrid role.",
    })
    kept, dropped = apply_location_filter(df, cfg)
    assert kept.empty
    assert len(dropped) == 1


def test_out_of_state_fully_remote_job_kept(cfg, make_jobs):
    df = make_jobs({
        "title": "Data Analyst (Remote)",
        "search_type": "remote",
        "state": "New York",
        "location": "New York, NY",
        "description": "Fully remote position working with SQL.",
    })
    kept, _ = apply_location_filter(df, cfg)
    assert len(kept) == 1


def test_out_of_state_job_with_no_remote_signal_dropped(cfg, make_jobs):
    df = make_jobs({
        "search_type": "remote",
        "state": "New York",
        "location": "New York, NY",
        "description": "Analyze sales data.",
    })
    kept, _ = apply_location_filter(df, cfg)
    assert kept.empty


def test_local_search_result_in_wrong_state_is_dropped(cfg, make_jobs):
    df = make_jobs({"state": "Massachusetts", "location": "Boston, Suffolk County"})
    kept, _ = apply_location_filter(df, cfg)
    assert kept.empty


def test_remote_jobs_dropped_when_remote_not_allowed(cfg, make_jobs):
    cfg["location"]["allow_remote"] = False
    df = make_jobs({
        "search_type": "remote",
        "state": "New York",
        "location": "New York, NY",
        "description": "Fully remote.",
    })
    kept, _ = apply_location_filter(df, cfg)
    assert kept.empty


# ---- edge cases ----

def test_filters_handle_empty_input(cfg):
    empty = pd.DataFrame()
    assert apply_basic_filters(empty, cfg).empty
    kept, dropped = apply_title_filter(empty, cfg)
    assert kept.empty and dropped.empty
    kept, dropped = apply_location_filter(empty, cfg)
    assert kept.empty and dropped.empty



def test_board_job_in_home_city_kept_even_if_hybrid(cfg, make_jobs):
    df = make_jobs({
        "search_type": "board", "state": "",
        "location": "Nashville, TN (Hybrid)", "workplace": "",
    })
    kept, _ = apply_location_filter(df, cfg)
    assert len(kept) == 1


def test_board_job_elsewhere_needs_explicit_remote(cfg, make_jobs):
    base = {"search_type": "board", "state": "", "location": "Austin, TX"}
    df = make_jobs(
        {**base, "workplace": "remote"},
        {**base, "workplace": "hybrid"},
        {**base, "workplace": ""},
    )
    kept, _ = apply_location_filter(df, cfg)
    assert list(kept["job_id"]) == ["adzuna-0"]