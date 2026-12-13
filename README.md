# Job Autopilot

**Finds internships and jobs for you around the clock, sends you the best new matches, and pre-fills application forms so applying takes minutes instead of an hour.**

- 🔎 **Finds jobs automatically.** It checks company career boards (Greenhouse, Lever, Ashby, and Workday when run from your own computer), the community-maintained [SimplifyJobs](https://github.com/SimplifyJobs) internship and new-grad lists (thousands of roles), and remote-job boards (Remote OK, Remotive, Arbeitnow, Adzuna). It runs every 6 hours on GitHub Actions for free; no server needed.
- 🎯 **Filters and ranks them for you.** Matches on title keywords, locations (`US` understands `Austin, TX`), recency, visa sponsorship, and your skills. Duplicates across sources are merged.
- 🔔 **Notifies you** with a digest of only *new* matches on Discord, Slack, Telegram, or email.
- 📋 **Dashboard.** A searchable, filterable page of every open match (works on phones), published on GitHub Pages or downloadable from each run.
- ✍️ **Pre-fills applications.** `jobpilot apply` opens each job in a browser and fills in your name, contact details, links, education, work authorization, EEO answers and custom questions, and uploads your resume. It can also draft cover letters and short answers with AI. **You review each form and click Submit, or let `--auto-submit` send the complete ones for you.**

```mermaid
flowchart LR
  A[Company job boards<br/>Greenhouse · Lever · Ashby · Workday] --> F
  B[Internship lists<br/>SimplifyJobs] --> F
  C[Remote boards<br/>Remote OK · Remotive · Adzuna] --> F
  F[Filter & score<br/>config.yaml] --> D[(SQLite<br/>seen jobs)]
  D --> N[Digest<br/>Discord · Slack · Telegram · Email]
  D --> W[Dashboard<br/>GitHub Pages]
  D --> P["jobpilot apply<br/>pre-filled forms → you submit"]
```

---

## Quick start: run it on GitHub (about 5 minutes)

1. **Create a repository** with these files (or fork it), and push.
2. **Edit [`config.yaml`](config.yaml)**: what you're looking for (title keywords, locations, skills, companies). The defaults cast a **wide net**: every internship, co-op and new-grad role in the US or remote, in any field, with computer engineering roles (embedded, firmware, chips, software, robotics) ranked first.
3. **Alerts work with no setup.** Each batch of new jobs is posted as an issue in your repo that @mentions you, and GitHub emails that to the address on your GitHub account (check it at [github.com/settings/emails](https://github.com/settings/emails); mentions must be on under [notification settings](https://github.com/settings/notifications)). Prefer a normal email from a Gmail account? Add the secrets `EMAIL_ADDRESS` and `EMAIL_APP_PASSWORD` (a Gmail [app password](https://myaccount.google.com/apppasswords), not your normal password), plus `EMAIL_TO` to deliver somewhere else. Discord, Slack and Telegram work too; see [Notifications](#notifications).
4. **Run it.** Open the *Actions* tab, enable workflows if asked, then *Job hunt → Run workflow*. After that it runs every 6 hours by itself.
5. **(Optional) Publish the dashboard.** *Settings → Pages → Source: GitHub Actions*, then add the repository **variable** (not a secret) `DEPLOY_PAGES` = `true`. Your dashboard will be at `https://<you>.github.io/<repo>/` and linked from every digest.
   Without Pages, download the `job-dashboard` artifact from any run and open `index.html`.

> **Public vs private repo:** the dashboard and `config.yaml` contain job listings and your search keywords, not personal data, but on a public repo anyone can see them. GitHub Pages on a *private* repo needs a paid plan; the downloadable artifact works on any plan.

## Run it on your computer (and apply)

### Easiest: double-click

1. On the GitHub page click **Code → Download ZIP** and unzip it (Windows: right-click → *Extract All*).
2. Install Python from [python.org/downloads](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH**.
3. Double-click **`apply-windows.bat`** (Windows) or **`apply-mac.command`** (Mac).
   - The first time, it installs everything, then opens `profile.yaml`. Fill in your real details and save.
   - Put your resume in the same folder, named `resume.pdf`.
4. Double-click it again. It finds jobs, then fills in and submits applications by itself. If a robot check (CAPTCHA) appears, it **beeps and waits** for you to solve it in the browser and press Enter. Jobs it can't finish are listed in `applications/needs-you-<date>.md`.

If Windows says "Windows protected your PC", choose *More info → Run anyway*. If a Mac says the file is from an unidentified developer, right-click it and choose *Open*. It won't start while `profile.yaml` still has the example details.

### From a terminal

Requires Python 3.10+.

```bash
git clone <your-repo-url> job-autopilot && cd job-autopilot
```

```bash
python -m venv .venv && source .venv/bin/activate
```

```bash
pip install -e ".[apply,ai]"
```

```bash
playwright install chromium
```

```bash
jobpilot init
```

`init` creates `profile.yaml` from the [example](profile.example.yaml). Fill it in and put your resume next to it as `resume.pdf`. **`profile.yaml` and your resume are git-ignored and never leave your machine.**

```bash
jobpilot run
```

```bash
jobpilot list
```

```bash
jobpilot apply
```

### How `jobpilot apply` works

It opens your top new matches (default 5, or pass job ids / any application URL) one at a time in a real Chrome window:

1. It goes straight to the application form (it clicks "Apply" where needed, including forms embedded in iframes).
2. It fills every **empty** field it can answer from `profile.yaml`, picks the right option in dropdowns, radio buttons and searchable selects, and uploads your resume.
3. If the form asks for a cover letter, it writes one (with AI, or from a template) and saves it under `applications/`.
4. With AI on, it drafts answers to open questions like *"Why do you want to work here?"*.
5. It **outlines everything** it did: 🟩 filled from your profile · 🟪 drafted by AI (read it!) · 🟧 needs you.
6. **You check the form and press Submit.** Then type `a` to mark it applied, `f` to fill again (after moving to the next page of a multi-step form such as Workday), Enter for the next job, or `q` to quit.

What it deliberately **won't** do (in either mode):
- tick consent, certification or "I agree" boxes, unless you add a `custom_answers` entry allowing it;
- overwrite anything already filled in;
- solve or get around CAPTCHAs.

### Auto-submit: apply in bulk

```bash
jobpilot apply --auto-submit
```

It works through your best new matches and **submits every application it can complete on its own**, then saves a screenshot of each confirmation under `applications/`. It skips a job, without submitting, when:

- a required question has no answer in `profile.yaml`;
- a cover letter or AI answer still contains an `[ADD: …]` placeholder;
- the site shows a CAPTCHA;
- the site needs an account or a multi-page application (Workday, iCIMS, Taleo, big-tech career sites);
- Submit gives no confirmation.

Skipped jobs go into `applications/needs-you-<date>.md` with links, so you can finish them by hand. They're marked `saved` and never retried automatically, so nothing is sent twice.

Limits keep you from looking like spam:

| Option | Default | Meaning |
|---|---|---|
| `--max-submit` | 25 | submissions per session |
| `--per-company` | 3 | applications per company per month (recruiters see every one) |
| *(fixed)* | 5 s | pause between submissions |

To make more forms complete without you:
- add AI (`ANTHROPIC_API_KEY`) for "why us?" questions;
- add your answers to common questions under `custom_answers` in `profile.yaml`;
- if you accept the tool ticking "I agree / I certify" boxes for you, uncomment the consent entry there.

Run it on your own computer, where you can see the browser. It isn't meant for GitHub Actions: that would need your resume and personal details on GitHub, and CAPTCHAs block cloud browsers.

It is built for Greenhouse-, Lever- and Ashby-style forms and ordinary HTML forms; anything it can't answer is outlined for you. Workday and other sites that require an account work page by page, and the browser profile in `.browser-data/` keeps you logged in between sessions.

**AI drafting (optional):** set `ANTHROPIC_API_KEY` ([get one](https://console.anthropic.com/)). The model and effort level are in `config.yaml` under `ai:`. Drafts use only what's in your profile and resume; missing facts become `[ADD: …]` placeholders instead of invented ones. Run with `--no-ai` to turn it off.

---

## Commands

| Command | What it does |
|---|---|
| `jobpilot run` | Fetch all sources → filter → save → notify → rebuild dashboard. `--no-notify` to skip messages, `--every 6h` to keep running on a server |
| `jobpilot list` | Best open matches in the terminal (`--min-score 6`, `--days 1`, `--status applied`, `--all`) |
| `jobpilot show <id>` | Full details and description for one job (any unique id prefix works) |
| `jobpilot apply [<id or url> ...]` | Pre-fill applications in a browser for you to review (`--top 10`, `--min-score`, `--no-ai`) |
| `jobpilot cover-letter <id or url>` | Write a tailored cover letter (`-o letter.txt`) |
| `jobpilot mark <id> <status>` | Track progress: `new saved applied interviewing offer rejected ignored` |
| `jobpilot report` | Rebuild `site/index.html` from the database |
| `jobpilot test-notify` | Send a test message to every configured channel |
| `jobpilot init` | Create `profile.yaml` and `data/` |

## Configuration

Everything is in [`config.yaml`](config.yaml), and every option is commented there. The most important ones:

| Key | Meaning |
|---|---|
| `search.title_keywords` | A job is kept only if its title contains one of these (whole words: `intern` matches *Interns* but not *Internal*) |
| `search.field_keywords` | …and also one of these (the kind of work: `engineer`, `firmware`, `fpga`, …). Empty = any field |
| `search.exclude_title` / `exclude_keywords` / `exclude_companies` | Drop jobs you don't want (`senior`, `security clearance`, …) |
| `search.locations` | `[US, Remote]`, `[Canada]`, `[London, Berlin]`, or `[]` for anywhere. Remote jobs pass if `allow_remote: true` |
| `search.needs_sponsorship` | `true` drops postings that say they don't sponsor visas or require citizenship |
| `search.skills` / `preferred_companies` | Boost the score; raise `min_score` to only keep jobs that match your skills |
| `search.max_age_days` | Ignore old postings |
| `notify.max_jobs` | Cap on jobs per digest (the rest are on the dashboard) |

### Adding companies

Find the company's careers page and look at the URL of a job:

| URL looks like | Add to `config.yaml` |
|---|---|
| `job-boards.greenhouse.io/`**`stripe`**`/jobs/…` | `greenhouse.boards: { stripe: Stripe }` (use `region: eu` for `job-boards.eu.greenhouse.io`) |
| `jobs.lever.co/`**`palantir`**`/…` | `lever.companies: { palantir: Palantir }` (for `jobs.eu.lever.co`: `cirrus: { name: Cirrus Logic, region: eu }`) |
| `jobs.ashbyhq.com/`**`ramp`**`/…` | `ashby.boards: { ramp: Ramp }` |
| **`nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite`**`/job/…` | `workday.sites: [{ url: "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite", name: NVIDIA }]` |

Workday is off by default because it refuses requests from GitHub's servers (`HTTP 429` in the run summary). It can work when you run `jobpilot run` on your own computer, and many Workday companies already appear through the SimplifyJobs lists.

A wrong token shows up in the run summary as `HTTP 404 - board/company not found`; it never stops the other sources.

### Notifications

Set any of these as GitHub **secrets** (or environment variables when running locally or in Docker). Every channel that's configured gets the digest.

| Channel | Variables |
|---|---|
| GitHub (default) | nothing: on GitHub Actions, if no other channel is set up, the digest is posted as an issue that @mentions you and GitHub emails it to you. Repository variable `NOTIFY_GITHUB=true` keeps it on alongside other channels; `false` turns it off |
| Discord | `DISCORD_WEBHOOK_URL` |
| Slack | `SLACK_WEBHOOK_URL` ([incoming webhook](https://api.slack.com/messaging/webhooks)) |
| Telegram | `TELEGRAM_BOT_TOKEN` (from @BotFather) + `TELEGRAM_CHAT_ID` |
| Email | `EMAIL_ADDRESS` + `EMAIL_APP_PASSWORD` ([Gmail app password](https://myaccount.google.com/apppasswords)); the server is picked automatically for Gmail, Outlook, Yahoo and iCloud. Others: add `SMTP_HOST` (+ `SMTP_PORT`). Optional `EMAIL_TO` to send somewhere else |
| Adzuna source | `ADZUNA_APP_ID` + `ADZUNA_APP_KEY` ([free key](https://developer.adzuna.com/)) |

Optional repository **variables**: `DEPLOY_PAGES=true` (publish dashboard), `DASHBOARD_URL` (custom link in digests).

## Other ways to deploy

**Docker on any server** (VPS, Raspberry Pi, Railway, Fly.io). It runs every 6 hours:

```bash
docker build -t job-autopilot .
```

```bash
docker run -d --name jobs --restart unless-stopped --env-file .env -v "$PWD/config.yaml:/app/config.yaml:ro" -v "$PWD/data:/app/data" -v "$PWD/site:/app/site" job-autopilot
```

**cron on Linux or macOS:** `17 */6 * * * cd /path/to/job-autopilot && .venv/bin/jobpilot run >> run.log 2>&1`

## Using it responsibly

- **Official and public sources only.** Every source is a public API or feed that companies and boards publish for exactly this purpose. LinkedIn and Indeed are deliberately **not** scraped: it breaks their terms and gets accounts banned. Use their own job alerts alongside this tool.
- **Polite by default.** Runs every 6 hours with retries and backoff. Remotive asks for at most about 4 requests a day, which the default schedule respects; Remote OK and Remotive ask that you credit them as the source, which the dashboard does.
- **You decide what gets sent.** By default you review every application. `--auto-submit` only sends forms it could fill completely from your own answers, caps applications per company, and lists everything else for you. Check `profile.yaml` carefully before using it: a wrong answer to "authorized to work?" goes to every company.
- **Your data stays yours.** Personal details exist only in your local `profile.yaml`. GitHub Actions only needs `config.yaml` and the notification secrets.

## Troubleshooting

| Problem | Fix |
|---|---|
| No notifications | Run *Actions → Job hunt* manually and read the summary; run `jobpilot test-notify` locally with the same variables |
| Too many or too few jobs | Adjust `title_keywords`, `locations`, `max_age_days` and `min_score`; the run summary shows how many jobs each filter removed |
| `HTTP 404` for a board | The board token is wrong or the company moved ATS; check the careers URL |
| Scheduled runs stopped | GitHub pauses schedules in repos with no activity for 60 days; re-enable the workflow in the Actions tab |
| First digest is huge | Expected: everything is new on the first run. Digests are capped at `notify.max_jobs`, and later digests only contain new postings |
| `apply` can't find Chrome | `playwright install chromium` |

## Project layout

```
jobpilot/
  sources/      one module per job source (fetch → Job records)
  matching.py   filters + scoring
  storage.py    SQLite: seen jobs, statuses, runs
  pipeline.py   one full run (fetch → match → store → notify → report)
  notify.py     Discord / Slack / Telegram / email digests
  report.py     static dashboard + JSON/CSV export (templates/dashboard.html)
  autofill.py   form detection and filling (Playwright)
  apply.py      interactive apply session
  ai.py         optional Claude-written cover letters and answers
  cli.py        `jobpilot` command
tests/          offline tests: every source, matching, pipeline, CLI, and real-browser form filling
```

**Adding a source:** create `jobpilot/sources/<name>.py` with `NAME` and `tasks(cfg, search)` that yields `(label, fn)` pairs, where `fn(http)` returns a list of `Job`. Register it in `jobpilot/sources/__init__.py` and add a fixture plus a test.

```bash
pip install -e ".[dev,apply,ai]" && pytest
```

## License

MIT
