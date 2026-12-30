import argparse
import csv
import os
import sqlite3
import subprocess
import sys
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from src.store import DECISION_STATUSES

load_dotenv()

CSV_FIELDS = ["job_id", "status", "decided_at", "note"]


def _repo_path():
    raw = os.getenv("DATA_REPO_PATH")
    if not raw:
        sys.exit("DATA_REPO_PATH is not set. Add it to .env (see .env.example).")
    path = Path(raw).expanduser()
    if not (path / ".git").exists():
        sys.exit(f"{path} is not a git clone of your data repo.")
    return path


def _git(repo, *args, check=True):
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True
    )
    if check and result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        sys.exit(f"git {args[0]} failed:\n{detail}")
    return result


def _open_readonly(db_path):
    """Open the database read-only so this tool can never alter the nightly copy."""
    db_path = Path(db_path)
    if not db_path.exists():
        sys.exit(f"{db_path} not found. The nightly run hasn't saved a database yet.")
    return sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)


def _read_decisions(csv_path):
    """Return {job_id: row} holding the latest decision for each job."""
    latest = {}
    if csv_path.exists():
        with csv_path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row.get("job_id") and row.get("status"):
                    latest[row["job_id"]] = row
    return latest


def _append_decision(csv_path, job_id, status, note=""):
    is_new = not csv_path.exists() or csv_path.stat().st_size == 0
    with csv_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if is_new:
            writer.writeheader()
        writer.writerow({
            "job_id": job_id,
            "status": status,
            "decided_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "note": note,
        })


def _find_jobs(conn, query):
    """Jobs that were sent to you whose company or title contains the text."""
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    like = f"%{escaped}%"
    return conn.execute(
        "SELECT job_id, title, company, status, fit_score, sent_at, url FROM jobs "
        "WHERE sent_at IS NOT NULL "
        "AND (title LIKE ? ESCAPE '\\' OR company LIKE ? ESCAPE '\\') "
        "ORDER BY sent_at DESC LIMIT 15",
        (like, like),
    ).fetchall()


def _get_job(conn, job_id):
    return conn.execute(
        "SELECT job_id, title, company, status, fit_score, sent_at, url "
        "FROM jobs WHERE job_id = ?",
        (job_id,),
    ).fetchone()


def cmd_mark(status, query, job_id, note):
    repo = _repo_path()
    _git(repo, "pull", "--rebase", "--autostash")

    with closing(_open_readonly(repo / "jobs.sqlite")) as conn:
        if job_id:
            found = _get_job(conn, job_id)
            rows = [found] if found else []
        else:
            rows = _find_jobs(conn, query)

    if not rows:
        sys.exit("No matching job that was sent to you. Try: python -m src.track list")
    if len(rows) > 1:
        print("Several jobs match. Re-run with --id <job_id> for the one you mean:\n")
        for r in rows:
            print(f"  {r[0]}   {r[1]} @ {r[2]}")
        sys.exit(1)

    job = rows[0]
    _append_decision(repo / "decisions.csv", job[0], status, note)
    _git(repo, "add", "decisions.csv")
    message = f"{status}: {job[2]} - {job[1]}".replace("\n", " ")[:100]
    _git(repo, "commit", "-m", message)
    if _git(repo, "push", check=False).returncode != 0:
        # The nightly run may have pushed in between, so sync and try once more
        _git(repo, "pull", "--rebase", "--autostash")
        _git(repo, "push")
    print(f"Recorded: {status} - {job[1]} @ {job[2]}")


def cmd_list(days):
    repo = _repo_path()
    _git(repo, "pull", "--rebase", "--autostash")
    decisions = _read_decisions(repo / "decisions.csv")
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    with closing(_open_readonly(repo / "jobs.sqlite")) as conn:
        rows = conn.execute(
            "SELECT job_id, title, company, status, fit_score, sent_at FROM jobs "
            "WHERE sent_at IS NOT NULL AND sent_at >= ? ORDER BY sent_at DESC",
            (cutoff,),
        ).fetchall()

    if not rows:
        print(f"No jobs were sent in the last {days} days.")
        return
    print(f"{'SENT':<11}{'SCORE':>5}  {'STATUS':<10} JOB")
    for job_id, title, company, status, score, sent_at in rows:
        shown = decisions[job_id]["status"] if job_id in decisions else status
        print(f"{sent_at[:10]:<11}{score:>5}  {shown:<10} {title} @ {company}")
        print(f"{'':28}id: {job_id}")


def cmd_summary():
    repo = _repo_path()
    _git(repo, "pull", "--rebase", "--autostash")
    with closing(_open_readonly(repo / "jobs.sqlite")) as conn:
        sent_ids = {
            r[0] for r in conn.execute("SELECT job_id FROM jobs WHERE sent_at IS NOT NULL")
        }
    decisions = {
        k: v for k, v in _read_decisions(repo / "decisions.csv").items() if k in sent_ids
    }
    counts = Counter(v["status"] for v in decisions.values())
    print(f"Jobs sent to you:  {len(sent_ids)}")
    print(f"Not yet reviewed:  {len(sent_ids) - len(decisions)}")
    for status in DECISION_STATUSES:
        if counts[status]:
            print(f"  {status:<10} {counts[status]}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m src.track",
        description="Log what you did with each job from the digest.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for status in DECISION_STATUSES:
        p = sub.add_parser(status, help=f"mark a job as {status}")
        p.add_argument("query", nargs="?", help="part of the company name or job title")
        p.add_argument("--id", dest="job_id", help="exact job id (shown by 'list')")
        p.add_argument("--note", default="", help="optional note")
    p = sub.add_parser("list", help="recent jobs sent to you, with their status")
    p.add_argument("--days", type=int, default=14)
    sub.add_parser("summary", help="counts of what you've done with sent jobs")

    args = parser.parse_args(argv)
    if args.command == "list":
        cmd_list(args.days)
    elif args.command == "summary":
        cmd_summary()
    else:
        if not (args.query or args.job_id):
            parser.error("give part of the company or title, or use --id")
        cmd_mark(args.command, args.query, args.job_id, args.note)


if __name__ == "__main__":
    main()