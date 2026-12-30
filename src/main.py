import argparse
from datetime import date
from html import escape

import pandas as pd

from src import store
from src.config import load_config
from src.fetch_boards import fetch_board_jobs, fill_descriptions
from src.fetch_jobs import (
    apply_basic_filters,
    apply_location_filter,
    apply_title_filter,
    fetch_jobs,
)
from src.notify import build_digest, send_digest
from src.resume_parser import load_resume_text
from src.scorer import score_jobs
from src.feedback import build_feedback


def run(max_jobs=None, send=True):
    cfg = load_config()
    resume = load_resume_text()
    applied = store.apply_decisions()
    print(f"{applied} logged decisions applied.")
    feedback = build_feedback(cfg)
    used = sum(1 for line in feedback.splitlines() if line.startswith("- "))
    print(f"{used} past decisions included in the scoring prompt.")
    adzuna = fetch_jobs(cfg)
    if adzuna.empty:
        raise RuntimeError(
            "Fetched 0 jobs from Adzuna. Check the Adzuna secrets and Adzuna's status."
        )
    boards = fetch_board_jobs(cfg)
    raw = pd.concat([f for f in (adzuna, boards) if not f.empty], ignore_index=True)
    raw = raw.drop_duplicates(subset="job_id").reset_index(drop=True)

    basic = apply_basic_filters(raw, cfg)
    titled, _ = apply_title_filter(basic, cfg)
    located, _ = apply_location_filter(titled, cfg)
    unseen = store.filter_unseen(located)
    new = fill_descriptions(unseen, cfg.get("boards", {}).get("max_detail_fetches", 40))
    print(
        f"{len(raw)} fetched ({len(boards)} from company boards), "
        f"{len(titled)} passed title filters, {len(located)} passed location filter, "
        f"{len(unseen)} not seen before, {len(new)} ready to score."
    )

    scored = score_jobs(new, resume, cfg, max_jobs=max_jobs, feedback=feedback)
    saved = store.save_scored(scored)
    print(f"Scored and saved {saved} jobs.")
    if len(new) > 0 and saved == 0:
        raise RuntimeError(
            f"Scored 0 of {len(new)} jobs. Check the Anthropic key, "
            "credit balance, and model name."
        )

    top = store.get_unsent(cfg["digest"]["min_fit_score"], cfg["digest"]["max_jobs"])
    print(f"{len(top)} jobs ready for the digest.")

    if top.empty:
        summary = (
            "No new jobs cleared the bar today.\n\n"
            f"Fetched {len(raw)}, passed title filters {len(titled)}, "
            f"passed location filter {len(located)}, new {len(unseen)}, scored {saved}."
        )
        print(summary)
        if send:
            body_html = "<p>" + escape(summary).replace("\n", "<br>") + "</p>"
            send_digest(f"Job digest {date.today():%b %d}: no new matches", summary, body_html)
        return top

    if send:
        subject, text, html = build_digest(top)
        send_digest(subject, text, html)
        store.set_status(top["job_id"].tolist(), "sent")
        print(f"Digest emailed with {len(top)} jobs.")
    else:
        for _, r in top.iterrows():
            print(f"[{r['fit_score']}] {r['title']} @ {r['company']}")
    return top


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-jobs", type=int, default=None,
                        help="cap how many jobs get scored this run")
    parser.add_argument("--no-email", action="store_true",
                        help="print the digest instead of emailing it")
    args = parser.parse_args()
    run(max_jobs=args.max_jobs, send=not args.no_email)