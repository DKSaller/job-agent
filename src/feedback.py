import os
import re
import sqlite3
import sys
from pathlib import Path

from dotenv import load_dotenv

from src import store


def _clean(text, limit=160):
    """Flatten to one line and strip angle brackets, so text can't close the prompt's tags."""
    text = re.sub(r"[<>]", "", str(text or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _line(example):
    line = f"- {_clean(example.get('title'))} @ {_clean(example.get('company'), 80)}"
    note = _clean(example.get("note"), 200)
    return f"{line} (reason: {note})" if note else line


def format_feedback(positive, negative):
    """Turn past decisions into a short prompt section. Returns "" if there are none."""
    if not positive and not negative:
        return ""
    lines = []
    if positive:
        lines.append("Jobs the candidate chose to apply to:")
        lines += [_line(e) for e in positive]
    if negative:
        if lines:
            lines.append("")
        lines.append("Jobs the candidate chose to skip (with their reason, if given):")
        lines += [_line(e) for e in negative]
    return "\n".join(lines)


def build_feedback(cfg):
    """Build the past-decisions section for this run, or "" if it shouldn't be used."""
    fcfg = cfg.get("feedback", {})
    if not fcfg.get("enabled", True):
        return ""
    positive, negative = store.get_feedback_examples(fcfg.get("max_examples_each", 8))
    if len(positive) + len(negative) < fcfg.get("min_examples", 3):
        return ""
    return format_feedback(positive, negative)


if __name__ == "__main__":
    # Preview what the nightly run will send, using your local clone of the data repo.
    load_dotenv()
    repo = os.getenv("DATA_REPO_PATH")
    if not repo:
        sys.exit("DATA_REPO_PATH is not set. Add it to .env.")
    db = Path(repo) / "jobs.sqlite"
    if not db.exists():
        sys.exit(f"{db} not found. Run 'git pull' inside the data repo first.")

    conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        positive, negative = store.get_feedback_examples(8, conn=conn)
    except sqlite3.OperationalError:
        sys.exit("The database predates decision tracking. Run the nightly job once, then pull.")
    finally:
        conn.close()

    text = format_feedback(positive, negative)
    print(text or "No decisions recorded in the database yet.")