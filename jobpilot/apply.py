"""Apply session: open each job and pre-fill it.

Two modes:
  * review (default) - you check each form and submit it yourself;
  * auto-submit      - forms that are completely filled are submitted for you. Anything that needs a
                       person (a CAPTCHA, a question it can't answer, a site that needs an account) is
                       skipped and listed in applications/needs-you-<date>.md for you to finish.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

from jobpilot.ai import AIError, AIUnavailable, Writer, template_cover_letter
from jobpilot.autofill import build_answers, compile_custom, fill_page, open_application, submit_application
from jobpilot.models import norm

log = logging.getLogger(__name__)
PROMPT = "  Review it in the browser and submit it yourself.  [a] mark applied · [f] fill again · [Enter] next · [q] quit > "

# Sites where applying needs an account / multi-page wizard: auto-submit leaves these to you.
ACCOUNT_SITES = re.compile(
    r"myworkdayjobs\.com|myworkdaysite\.com|icims\.com|taleo\.net|successfactors|oraclecloud\.com|brassring\.com"
    r"|eightfold\.ai|jobs\.apple\.com|amazon\.jobs|metacareers\.com|careers\.microsoft\.com|google\.com/about/careers"
    r"|tesla\.com|lifeattiktok\.com|bytedance\.com|linkedin\.com|indeed\.com|ultipro\.com|adp\.com",
    re.I,
)
OUTCOME_TEXT = {
    "captcha": "robot check (CAPTCHA) - skipped",
    "errors": "the site rejected an answer - check the highlighted fields",
    "no_button": "couldn't find the Submit button (multi-step or unusual form)",
    "unconfirmed": "clicked Submit but saw no confirmation - check your email before re-applying",
}


class Materials:
    """Per-job cover letter + AI answers, created lazily (only if the form asks) and saved to disk."""

    def __init__(self, job: dict, profile: dict, writer: Writer | None, folder: Path):
        self.job, self.profile, self.writer, self.folder = job, profile, writer, folder
        self.page_text = ""
        self.has_placeholders = False  # [ADD: ...] left in a letter/answer -> never auto-submit
        self._letter: str | None = None

    def _save(self, name: str, text: str, append: bool = False) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / name
        with path.open("a" if append else "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def cover_letter_text(self) -> str:
        if self._letter is None:
            letter = None
            if self.writer:
                try:
                    letter = self.writer.cover_letter(self.job, self.page_text)
                    print("  ✎ cover letter drafted with AI")
                except AIUnavailable as exc:
                    print(f"  AI turned off: {exc}")
                    self.writer = None
                except AIError as exc:
                    print(f"  AI cover letter failed ({exc}); using the template")
            self._letter = letter or template_cover_letter(self.profile, self.job)
            self.has_placeholders |= "[ADD" in self._letter
            path = self._save("cover_letter.txt", self._letter)
            print(f"  cover letter saved: {path}")
        return self._letter

    def cover_letter_file(self) -> str:
        static = self.profile.get("cover_letter_path")
        if static and Path(static).is_file() and not self.writer:
            return static
        self.cover_letter_text()
        return str(self.folder / "cover_letter.txt")

    def answer(self, question: str, max_words: int) -> str:
        if not self.writer:
            raise AIError("AI is off")
        try:
            text = self.writer.answer(question, self.job, self.page_text, max_words)
        except AIUnavailable:
            self.writer = None
            raise
        self.has_placeholders |= "[ADD" in text
        self._save("answers.md", f"## {question}\n\n{text}\n\n", append=True)
        return text


def _folder(job: dict, root: str) -> Path:
    slug = "-".join(filter(None, [norm(job.get("company"))[:30], norm(job.get("title"))[:50]])).replace(
        " ", "-"
    )
    return Path(root) / f"{date.today():%Y-%m-%d}-{slug or 'job'}-{job.get('id', '')}".rstrip("-")


def _page_text(page) -> str:
    texts = []
    for frame in page.frames[:4]:
        try:
            texts.append(frame.locator("body").inner_text(timeout=3000))
        except Exception:  # noqa: BLE001
            continue
    return "\n".join(texts)[:12000]


def _write_needs_you(needs: list[tuple[dict, str]], out_dir: str) -> Path | None:
    if not needs:
        return None
    path = Path(out_dir) / f"needs-you-{date.today():%Y-%m-%d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for job, reason in needs:
            fh.write(f"- [ ] [{job.get('title') or job['url']} — {job.get('company', '')}]({job['url']})  \n")
            fh.write(f"      {reason}\n")
    return path


def run_session(
    jobs: list[dict],
    profile: dict,
    config: dict,
    store=None,
    *,
    use_ai: bool = True,
    headless: bool = False,
    out_dir: str = "applications",
    browser_dir: str = ".browser-data",
    input_fn=input,
    auto_submit: bool = False,
    ask_on_captcha: bool = True,
    max_submit: int = 25,
    max_per_company: int = 3,
    pause_seconds: float = 5.0,
) -> dict[str, int]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise SystemExit(
            "The apply helper needs Playwright:\n  pip install 'job-autopilot[apply]'\n  playwright install chromium"
        ) from exc

    writer = None
    if use_ai:
        ai_cfg = config.get("ai") or {}
        try:
            writer = Writer(profile, model=ai_cfg.get("model"), effort=ai_cfg.get("effort"))
            print(f"AI drafting on ({writer.model}).")
        except AIUnavailable as exc:
            print(f"AI drafting off: {exc}")

    resume = profile.get("resume_path")
    if not resume or not Path(resume).is_file():
        print(f"⚠ resume_path in profile.yaml not found ({resume!r}) - resume uploads will be left for you.")
        resume = None

    answers, custom = build_answers(profile), compile_custom(profile)
    counts = {"opened": 0, "applied": 0, "submitted": 0, "needs_you": 0}
    needs: list[tuple[dict, str]] = []

    def leave_for_you(job: dict, reason: str, remember: bool = True) -> None:
        print(f"  → left for you: {reason}")
        needs.append((job, reason))
        counts["needs_you"] += 1
        if remember and store is not None and job.get("id"):
            store.set_status(job["id"], "saved", note=f"needs you: {reason}")  # never auto-retried

    with sync_playwright() as pw:
        # A persistent profile keeps you logged in to Workday / LinkedIn / etc. between sessions.
        context = pw.chromium.launch_persistent_context(browser_dir, headless=headless, no_viewport=True)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            for i, job in enumerate(jobs, 1):
                print(
                    f"\n[{i}/{len(jobs)}] {job.get('title')} — {job.get('company')} · {job.get('location', '')}"
                )
                print(f"  {job.get('url')}")
                url = job.get("apply_url") or job["url"]

                if auto_submit:
                    if counts["submitted"] >= max_submit:
                        print(f"  reached --max-submit {max_submit}; stopping.")
                        break
                    if ACCOUNT_SITES.search(url):
                        leave_for_you(job, "this site needs an account / multi-page application")
                        continue
                    company = job.get("company") or ""
                    if (
                        store is not None
                        and company
                        and store.recent_applications(company) >= max_per_company
                    ):
                        print(
                            f"  skipped: already applied to {max_per_company}+ jobs at {company} this month"
                        )
                        continue

                materials = Materials(job, profile, writer, _folder(job, out_dir))
                try:
                    open_application(page, url)
                except Exception as exc:  # noqa: BLE001
                    print(f"  could not open the page ({type(exc).__name__}); it may still be loading.")
                counts["opened"] += 1
                materials.page_text = _page_text(page)

                def fill(materials: Materials = materials):
                    return fill_page(
                        page,
                        answers,
                        custom=custom,
                        resume=resume,
                        cover_letter_text=materials.cover_letter_text,
                        cover_letter_file=materials.cover_letter_file,
                        ai_answer=materials.answer if materials.writer else None,
                    )

                if auto_submit:
                    fill()
                    page.wait_for_timeout(800)
                    report = fill()  # second pass: questions that appear after answering others
                    print(report.summary())
                    writer = materials.writer
                    problems = list(dict.fromkeys(report.attention))
                    if materials.has_placeholders:
                        problems.append("a cover letter/answer still has [ADD: ...] placeholders")
                    if problems:
                        leave_for_you(job, "fill in: " + "; ".join(p[:60] for p in problems[:3]))
                        continue

                    def solve_robot_check() -> bool:
                        try:
                            page.bring_to_front()
                        except Exception:  # noqa: BLE001
                            pass
                        print("\a  🤖 Robot check on screen! Solve it in the browser window.")
                        return (
                            input_fn("     Press Enter when done (s = skip this job) > ").strip().lower()
                            != "s"
                        )

                    outcome = submit_application(
                        page, on_captcha=solve_robot_check if ask_on_captcha else None
                    )
                    if outcome == "submitted":
                        counts["submitted"] += 1
                        counts["applied"] += 1
                        if store is not None and job.get("id"):
                            store.set_status(job["id"], "applied", note="auto-submitted")
                        try:
                            materials.folder.mkdir(parents=True, exist_ok=True)
                            page.screenshot(path=str(materials.folder / "confirmation.png"), full_page=True)
                        except Exception:  # noqa: BLE001
                            pass
                        print("  ✓ submitted (confirmation saved)")
                    else:
                        leave_for_you(job, OUTCOME_TEXT.get(outcome, outcome))
                    page.wait_for_timeout(int(pause_seconds * 1000))
                    continue

                choice = "f"
                while choice == "f":
                    report = fill()
                    print(report.summary())
                    choice = input_fn(PROMPT).strip().lower()
                writer = materials.writer  # keep AI off for later jobs if it failed hard
                if choice == "a":
                    counts["applied"] += 1
                    if store is not None and job.get("id"):
                        store.set_status(job["id"], "applied")
                    print("  marked as applied ✓")
                elif choice == "q":
                    break
        finally:
            context.close()

    path = _write_needs_you(needs, out_dir)
    if path:
        print(f"\n{len(needs)} application(s) need you - list with links: {path}")
    return counts
