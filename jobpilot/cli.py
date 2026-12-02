"""Command line: `jobpilot <command>` (or `python -m jobpilot <command>`)."""

from __future__ import annotations

import argparse
import logging
import re
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from jobpilot import __version__
from jobpilot.config import load_config, load_profile
from jobpilot.storage import STATUSES, Store

log = logging.getLogger("jobpilot")


def _store(args, config) -> Store:
    return Store(args.db or config["storage"]["path"])


def _duration(text: str) -> int:
    m = re.fullmatch(r"\s*(\d+)\s*([smhd]?)\s*", text or "")
    if not m:
        raise argparse.ArgumentTypeError("use e.g. 30m, 6h or 1d")
    return int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def _age(iso: str | None) -> str:
    from jobpilot.util import from_iso, utcnow

    dt = from_iso(iso)
    if not dt:
        return "  -"
    days = (utcnow() - dt).days
    return f"{days:>2}d"


def _cut(text: str, width: int) -> str:
    text = text or ""
    return text if len(text) <= width else text[: width - 1] + "…"


# -- commands -------------------------------------------------------------------------------------------
def cmd_init(args) -> int:
    root = Path(args.config).resolve().parent
    created = []
    profile = Path(args.profile)
    example = root / "profile.example.yaml"
    if not profile.exists() and example.exists():
        shutil.copy(example, profile)
        created.append(str(profile))
    (root / "data").mkdir(exist_ok=True)
    print("Job Autopilot is set up." + (f" Created: {', '.join(created)}" if created else ""))
    print(
        "\nNext steps:\n"
        "  1. Edit config.yaml   - what you're looking for (keywords, locations, companies)\n"
        "  2. Edit profile.yaml  - your details for pre-filling applications (stays on your machine)\n"
        "  3. jobpilot run       - find jobs now (dashboard: site/index.html)\n"
        "  4. jobpilot list      - see the best matches in the terminal\n"
        "  5. jobpilot apply     - open the top matches in a browser, pre-filled for you to review\n"
    )
    return 0


def cmd_run(args) -> int:
    from jobpilot.pipeline import run, summary

    while True:
        config = load_config(args.config)
        with _store(args, config) as store:
            result = run(config, store, send=not args.no_notify)
        print(summary(result))
        if not args.every:
            # Fail loudly (e.g. a red GitHub Actions run) when nothing could be fetched at all.
            all_failed = result.fetched == 0 and any(s.errors for s in result.sources.values())
            return 1 if all_failed else 0
        print(f"\nNext run in {args.every // 60} min (Ctrl+C to stop)…")
        time.sleep(args.every)


def cmd_list(args) -> int:
    config = load_config(args.config)
    status = None if args.all else (args.status or ["new", "saved"])
    with _store(args, config) as store:
        if args.all:
            rows = store.query(min_score=args.min_score, new_within_days=args.days, limit=args.limit)
        else:
            rows = store.open_jobs(
                float(config["report"].get("keep_days", 3)),
                status=status,
                min_score=args.min_score,
                new_within_days=args.days,
                limit=args.limit,
            )
    if not rows:
        print("No jobs yet - run `jobpilot run` first (or loosen the filters in config.yaml).")
        return 0
    print(f"{'id':<12}  {'score':>5}  {'age':>3}  {'company':<22}  {'title':<46}  location")
    for r in rows:
        print(
            f"{r['id']:<12}  {r['score']:>5g}  {_age(r.get('posted_at') or r.get('first_seen'))}  "
            f"{_cut(r['company'], 22):<22}  {_cut(r['title'], 46):<46}  {_cut(r['location'], 30)}"
            + (f"  [{r['status']}]" if r["status"] != "new" else "")
        )
    print(f"\n{len(rows)} job(s). Open one: jobpilot show <id>   Apply: jobpilot apply <id>")
    return 0


def cmd_show(args) -> int:
    config = load_config(args.config)
    with _store(args, config) as store:
        r = store.get(args.id)
    print(f"{r['title']}\n{r['company']} · {r['location']}{' · remote' if r['remote'] else ''}")
    print(f"score {r['score']:g} ({'; '.join(r['reasons'])})")
    print(f"source {r['source']} · posted {r.get('posted_at') or 'unknown'} · status {r['status']}")
    if r.get("salary"):
        print(f"salary {r['salary']}")
    print(f"{r['url']}\n")
    print((r.get("description") or "(no description from this source - open the link)")[:3000])
    return 0


def cmd_mark(args) -> int:
    config = load_config(args.config)
    with _store(args, config) as store:
        r = store.set_status(args.id, args.status, note=args.note)
    print(f"{r['id']}  {r['title']} @ {r['company']}  ->  {r['status']}")
    return 0


def _resolve_jobs(store: Store, refs: list[str]) -> list[dict]:
    jobs = []
    for ref in refs:
        if ref.startswith("http"):
            host = urlsplit(ref).netloc
            jobs.append(
                {"id": "", "title": "", "company": host, "location": "", "url": ref, "description": ""}
            )
        else:
            jobs.append(store.get(ref))
    return jobs


PERSONAL_KEYS = ("first_name", "last_name", "email", "phone", "linkedin", "github", "school", "summary")


def example_leftovers(profile: dict, profile_path: str | Path) -> list[str]:
    """Fields in profile.yaml still holding the values from profile.example.yaml."""
    import yaml

    example = Path(profile_path).resolve().parent / "profile.example.yaml"
    if not example.is_file():
        return []
    ex = yaml.safe_load(example.read_text(encoding="utf-8")) or {}
    return [k for k in PERSONAL_KEYS if ex.get(k) and str(profile.get(k) or "").strip() == str(ex[k]).strip()]


def cmd_apply(args) -> int:
    from jobpilot.apply import run_session

    config = load_config(args.config)
    profile = load_profile(args.profile)
    leftovers = example_leftovers(profile, args.profile)
    if leftovers:
        message = f"profile.yaml still has the example {', '.join(leftovers)} - replace them with your own."
        if args.auto_submit:
            print(
                f"error: {message}\nAuto-submit won't send applications with someone else's details.",
                file=sys.stderr,
            )
            return 2
        print(f"warning: {message}")
    with _store(args, config) as store:
        if args.refs:
            jobs = _resolve_jobs(store, args.refs)
        else:
            jobs = store.open_jobs(
                float(config["report"].get("keep_days", 3)),
                status="new",
                min_score=args.min_score,
                limit=args.top or (args.max_submit * 3 if args.auto_submit else 5),
            )
        if not jobs:
            print("Nothing to apply to. Run `jobpilot run`, or pass job ids / URLs.")
            return 0
        if args.auto_submit:
            print(
                f"AUTO-SUBMIT is on: up to {args.max_submit} complete applications will be submitted without asking\n"
                f"(max {args.per_company} per company per month). If a robot check appears it beeps and waits\n"
                "for you to solve it. Jobs it can't finish are listed at the end. Ctrl+C stops it."
            )
        else:
            print(f"Opening {len(jobs)} application(s). You review and submit each one.")
        counts = run_session(
            jobs,
            profile,
            config,
            store,
            use_ai=not args.no_ai,
            headless=args.headless,
            auto_submit=args.auto_submit,
            ask_on_captcha=not args.headless,
            max_submit=args.max_submit,
            max_per_company=args.per_company,
        )
    if args.auto_submit:
        print(f"\nDone: submitted {counts['submitted']}, {counts['needs_you']} need you.")
    else:
        print(f"\nDone: opened {counts['opened']}, marked {counts['applied']} as applied.")
    return 0


def cmd_cover_letter(args) -> int:
    from jobpilot.ai import AIError, AIUnavailable, Writer, template_cover_letter

    config = load_config(args.config)
    profile = load_profile(args.profile)
    with _store(args, config) as store:
        job = _resolve_jobs(store, [args.ref])[0]
    if not job.get("description") and job["url"].startswith("http"):
        try:
            from jobpilot.http import Http
            from jobpilot.util import html_to_text

            job["description"] = html_to_text(Http().session.get(job["url"], timeout=30).text, limit=12000)
        except Exception as exc:  # noqa: BLE001
            log.info("could not fetch the posting: %s", exc)
    letter = None
    if not args.no_ai:
        try:
            ai_cfg = config.get("ai") or {}
            letter = Writer(profile, model=ai_cfg.get("model"), effort=ai_cfg.get("effort")).cover_letter(job)
        except (AIUnavailable, AIError) as exc:
            print(f"(AI unavailable: {exc} - using the template)\n", file=sys.stderr)
    letter = letter or template_cover_letter(profile, job)
    if args.out:
        Path(args.out).write_text(letter, encoding="utf-8")
        print(f"Saved to {args.out}")
    else:
        print(letter)
    return 0


def cmd_report(args) -> int:
    from jobpilot.report import build_site

    config = load_config(args.config)
    with _store(args, config) as store:
        rows = store.open_jobs(float(config["report"].get("keep_days", 3)))
    path = build_site(rows, config["report"]["output_dir"], config["report"].get("title", "Job Autopilot"))
    print(f"Dashboard with {len(rows)} jobs: {path}")
    return 0


def cmd_test_notify(args) -> int:
    from jobpilot.http import Http
    from jobpilot.notify import configured_channels, notify
    from jobpilot.pipeline import dashboard_url

    channels = configured_channels()
    if not channels:
        print(
            "No channels configured. Set DISCORD_WEBHOOK_URL, SLACK_WEBHOOK_URL, TELEGRAM_BOT_TOKEN + "
            "TELEGRAM_CHAT_ID, or SMTP_HOST + EMAIL_TO (see README)."
        )
        return 1
    sample = [
        {
            "id": "test",
            "title": "Software Engineering Intern (test message)",
            "company": "Job Autopilot",
            "location": "Remote",
            "posted_at": None,
            "score": 9,
            "reasons": ["this is a test"],
            "url": "https://github.com/topics/job-search",
        }
    ]
    for channel, status in notify(sample, 1, Http(), dashboard=dashboard_url()).items():
        print(f"{channel}: {status}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="jobpilot", description="Find internships & jobs automatically and pre-fill applications."
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("-c", "--config", default="config.yaml", help="search config (default: config.yaml)")
    p.add_argument("-p", "--profile", default="profile.yaml", help="your details (default: profile.yaml)")
    p.add_argument("--db", help="SQLite database path (default: storage.path in config)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create profile.yaml and data/").set_defaults(fn=cmd_init)

    s = sub.add_parser("run", help="fetch all sources, store matches, notify, rebuild dashboard")
    s.add_argument("--no-notify", action="store_true", help="don't send notifications")
    s.add_argument("--every", type=_duration, help="keep running, e.g. --every 6h (for servers without cron)")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("list", help="show the best matches")
    s.add_argument("--status", nargs="+", choices=STATUSES)
    s.add_argument("--all", action="store_true", help="every status, including closed jobs")
    s.add_argument("--min-score", type=float)
    s.add_argument("--days", type=float, help="only jobs found in the last N days")
    s.add_argument("-n", "--limit", type=int, default=40)
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("show", help="details for one job")
    s.add_argument("id")
    s.set_defaults(fn=cmd_show)

    s = sub.add_parser("mark", help="set a job's status")
    s.add_argument("id")
    s.add_argument("status", choices=STATUSES)
    s.add_argument("--note")
    s.set_defaults(fn=cmd_mark)

    s = sub.add_parser("apply", help="pre-fill applications in a browser (you submit, or --auto-submit)")
    s.add_argument(
        "refs", nargs="*", help="job ids (or prefixes) or application URLs; default: top new matches"
    )
    s.add_argument(
        "--top", type=int, help="how many top matches to try (default 5; with --auto-submit 3x --max-submit)"
    )
    s.add_argument("--min-score", type=float)
    s.add_argument("--no-ai", action="store_true", help="don't use Claude for cover letters / answers")
    s.add_argument(
        "--auto-submit",
        action="store_true",
        help="submit applications that are completely filled, without asking; the rest are listed for you",
    )
    s.add_argument("--max-submit", type=int, default=25, help="auto-submit at most this many (default 25)")
    s.add_argument(
        "--per-company",
        type=int,
        default=3,
        help="auto-submit at most this many per company per month (default 3)",
    )
    s.add_argument("--headless", action="store_true", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_apply)

    s = sub.add_parser("cover-letter", help="write a cover letter for a job id or URL")
    s.add_argument("ref")
    s.add_argument("-o", "--out")
    s.add_argument("--no-ai", action="store_true")
    s.set_defaults(fn=cmd_cover_letter)

    sub.add_parser("report", help="rebuild the dashboard from the database").set_defaults(fn=cmd_report)
    sub.add_parser("test-notify", help="send a test message to configured channels").set_defaults(
        fn=cmd_test_notify
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s" if args.verbose else "%(message)s",
    )
    if not args.verbose:
        for noisy in ("urllib3", "httpx", "httpx2", "anthropic"):
            logging.getLogger(noisy).setLevel(logging.ERROR)
    try:
        return args.fn(args) or 0
    except (FileNotFoundError, KeyError, ValueError) as exc:
        print(f"error: {exc.args[0] if exc.args else exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
