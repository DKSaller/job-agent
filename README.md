\# Job Agent



!\[Tests](https://github.com/DKSaller/job-agent/actions/workflows/tests.yml/badge.svg)



An automated job-search pipeline. Every night it pulls fresh postings, filters out obvious mismatches, has an LLM score each remaining job against my resume, and emails me a ranked digest to read in the morning.



> The agent finds and ranks jobs. It does not apply for me. I read every posting and apply by hand.



\## How it works



```mermaid

flowchart LR

&#x20;   S\["GitHub Actions<br/>nightly, 12:17 AM Central"] --> A

&#x20;   A\["Adzuna API<br/>local + remote searches"] --> B\["Normalize into<br/>one DataFrame"]

&#x20;   B --> C\["Cheap filters<br/>title, salary, location"]

&#x20;   C --> D\[("SQLite<br/>skip jobs already seen")]

&#x20;   D --> E\["Claude scores fit<br/>against my resume"]

&#x20;   E --> F\[("SQLite<br/>save scores")]

&#x20;   F --> G\["Email digest<br/>top matches"]

```



1\. \*\*Fetch.\*\* Searches the Adzuna API for each target title near Nashville, plus a nationwide remote search. Failed requests are retried with backoff.

2\. \*\*Filter (free).\*\* Rules in `config.yaml` drop excluded seniority words, off-target titles, jobs below a salary floor, and out-of-area jobs that aren't clearly fully remote.

3\. \*\*Deduplicate.\*\* A SQLite database remembers every job already scored, so each run only handles new postings.

4\. \*\*Score.\*\* Each remaining job and my resume go to the Claude API, which returns validated JSON: a 0-100 fit score, matching skills, gaps, a short reason, and an apply recommendation.

5\. \*\*Digest.\*\* The top matches above a score threshold are emailed to me, then marked as sent so they never repeat.

6\. \*\*Schedule.\*\* GitHub Actions runs the whole pipeline nightly, with the database persisted between runs in the Actions cache.



\## Design decisions



\- \*\*Job board API, not scraping.\*\* Scraping LinkedIn or Indeed violates their terms and breaks constantly. Adzuna's API is stable and legitimate.

\- \*\*Cheap filters before the LLM.\*\* Title, salary, and location rules cost nothing, so the model only scores plausible matches. That keeps the cost to pennies per day.

\- \*\*Human in the loop.\*\* Auto-applying produces generic applications and gets flagged by applicant tracking systems. The agent saves time on searching and triage, and I make the final call.

\- \*\*Job text is treated as untrusted.\*\* Postings come from the open internet. The scorer prompt tells the model to evaluate posting text as data and never follow instructions inside it, model output is validated with Pydantic, and the email escapes all job text and only allows `http(s)` links.

\- \*\*Resume contact details are redacted\*\* before any text is sent to an outside API.

\- \*\*Config-driven.\*\* Titles, location rules, salary floor, skills, deal-breakers, and score thresholds all live in `config.yaml`, so tuning the agent never means editing code.

\- \*\*Location rule.\*\* Jobs near home can be on-site, hybrid, or remote. Anywhere else must be clearly fully remote. This is enforced twice: a keyword filter in code, and an instruction to the scorer, since Adzuna truncates descriptions.

\- \*\*Secrets stay out of the repo.\*\* API keys, my config, and my resume live in GitHub Secrets and are written to disk only on the runner.



\## Sample digest



!\[Sample digest](docs/sample-digest.png)



\## Tech stack



Python 3.13, pandas, requests, SQLite, Pydantic, pdfplumber, the Anthropic API, pytest, GitHub Actions.



\## Setup



1\. Clone the repo and create a virtual environment.



&#x20;  Windows (PowerShell):

&#x20;  ```powershell

&#x20;  py -3.13 -m venv .venv

&#x20;  .venv\\Scripts\\Activate.ps1

&#x20;  ```

&#x20;  macOS / Linux:

&#x20;  ```bash

&#x20;  python3 -m venv .venv

&#x20;  source .venv/bin/activate

&#x20;  ```



2\. Install dependencies:

&#x20;  ```bash

&#x20;  pip install -r requirements.txt

&#x20;  ```



3\. Create your private settings from the templates:

&#x20;  ```bash

&#x20;  cp config.example.yaml config.yaml

&#x20;  cp .env.example .env

&#x20;  ```

&#x20;  Edit `config.yaml` with your target titles, location, and preferences. Fill in `.env` with an \[Adzuna](https://developer.adzuna.com) key, an \[Anthropic](https://console.anthropic.com) API key, and a Gmail address with an \[app password](https://myaccount.google.com/security).



4\. Put your resume at `data/resume.pdf`, then parse it:

&#x20;  ```bash

&#x20;  python -m src.resume\_parser

&#x20;  ```



5\. Try a dry run that scores a few jobs and prints results instead of emailing:

&#x20;  ```bash

&#x20;  python -m src.main --no-email --max-jobs 5

&#x20;  ```



6\. Run it for real:

&#x20;  ```bash

&#x20;  python -m src.main

&#x20;  ```



\## Running it on a schedule



The included GitHub Actions workflow (`.github/workflows/daily.yml`) runs nightly. Add these repository secrets: `ANTHROPIC\_API\_KEY`, `ADZUNA\_APP\_ID`, `ADZUNA\_APP\_KEY`, `EMAIL\_ADDRESS`, `EMAIL\_APP\_PASSWORD`, `CONFIG\_YAML` (the contents of your `config.yaml`), and `RESUME\_TEXT` (the contents of `data/resume.txt`).



\## Tests



```bash

python -m pytest -v

```



The suite covers the filters, the database layer, scorer parsing and validation, and the email digest. It uses fake data and a temporary database, so it makes no API calls and costs nothing to run.



\## Project structure



```

src/

&#x20; fetch\_jobs.py     # Adzuna fetching, normalization, and filters

&#x20; resume\_parser.py  # PDF to redacted text

&#x20; scorer.py         # LLM fit scoring with validated output

&#x20; store.py          # SQLite history and sent/unsent tracking

&#x20; notify.py         # email digest

&#x20; main.py           # pipeline entry point

tests/              # pytest suite

```



\## Limitations



\- Adzuna returns truncated job descriptions, so the scorer sometimes lacks the full requirements. Fit scores are estimates, not verdicts.

\- The remote-job keyword filter is deliberately conservative and will occasionally drop a remote role that mentions "hybrid" or "onsite" somewhere in its text.

\- Coverage depends on what Adzuna indexes.



\## Ideas for next steps



\- Fetch the full posting for high-scoring jobs before the final score.

\- Add more sources, such as Greenhouse and Lever company boards.

\- Draft tailored cover letter suggestions for top matches.

\- Build a Tableau or Power BI dashboard on the job history (scores by source, most-requested skills).



\---



Built by Donald Saller (\[GitHub](https://github.com/DKSaller)).

