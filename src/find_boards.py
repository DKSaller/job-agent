import re
import sys
import time

from src.fetch_boards import GREENHOUSE_LIST, LEVER_HOSTS, _get_json

ANALYST_RE = re.compile(
    r"analy|insight|report|business intelligence|\bbi\b|\bdata\b", re.IGNORECASE
)


def _candidates(name):
    """Likely board slugs for a company name."""
    words = re.findall(r"[a-z0-9]+", name.lower())
    if not words:
        return []
    options = ["".join(words), "-".join(words)]
    if len(words) > 1:
        options.append(words[0])
    return list(dict.fromkeys(options))


def _check_greenhouse(slug):
    """Return (total jobs, analyst-type jobs, sample link) or None if no such board."""
    _, data = _get_json(GREENHOUSE_LIST.format(slug=slug))
    if not isinstance(data, dict):
        return None
    jobs = data.get("jobs", [])
    relevant = sum(bool(ANALYST_RE.search(j.get("title", ""))) for j in jobs)
    sample = jobs[0].get("absolute_url", "") if jobs else ""
    return len(jobs), relevant, sample


def _check_lever(slug):
    for host in LEVER_HOSTS:  # some companies are hosted in the EU region
        _, data = _get_json(f"{host}/v0/postings/{slug}", params={"mode": "json"})
        if isinstance(data, list) and data:
            relevant = sum(bool(ANALYST_RE.search(p.get("text", ""))) for p in data)
            return len(data), relevant, data[0].get("hostedUrl", "")
    return None


def find(names):
    found = {"greenhouse": [], "lever": []}
    checks = (("greenhouse", _check_greenhouse), ("lever", _check_lever))

    for name in names:
        hits = []
        for slug in _candidates(name):
            for system, check in checks:
                result = check(slug)
                time.sleep(0.5)
                if result:
                    hits.append((system, slug, result))

        if not hits:
            print(f"--  {name}: not found on Greenhouse or Lever (may use another system)")
            continue
        for system, slug, (total, relevant, sample) in hits:
            print(
                f"OK  {name}: {system} '{slug}' - {total} open jobs, "
                f"{relevant} analyst/data-type"
            )
            print(f"      confirm it's the right company: {sample}")
            found[system].append(slug)

    print("\nAfter confirming the links, paste the right ones into config.yaml:\n")
    print("boards:")
    for system in ("greenhouse", "lever"):
        slugs = list(dict.fromkeys(found[system]))
        if slugs:
            print(f"  {system}:")
            for slug in slugs:
                print(f'    - "{slug}"')


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 2 and args[0] == "--file":
        with open(args[1], encoding="utf-8") as f:
            names = [line.strip() for line in f if line.strip()]
    else:
        names = args

    if not names:
        print('Usage: python -m src.find_boards "Company One" "Company Two"')
        print("   or: python -m src.find_boards --file data\\companies.txt")
    else:
        find(names)