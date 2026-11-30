"""Interactive apply session: open each job, pre-fill it, then you review and submit it yourself."""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

from jobpilot.ai import AIError, AIUnavailable, Writer, template_cover_letter
from jobpilot.autofill import build_answers, compile_custom, fill_page, open_application
from jobpilot.models import norm

log = logging.getLogger(__name__)
PROMPT = "  Review it in the browser and submit it yourself.  [a] mark applied · [f] fill again · [Enter] next · [q] quit > "


class Materials:
    """Per-job cover letter + AI answers, created lazily (only if the form asks) and saved to disk."""

    def __init__(self, job: dict, profile: dict, writer: Writer | None, folder: Path):
        self.job, self.profile, self.writer, self.folder = job, profile, writer, folder
        self.page_text = ""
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
            print(
                f"AI drafting on ({writer.model}). Everything it writes is outlined in purple for you to review."
            )
        except AIUnavailable as exc:
            print(f"AI drafting off: {exc}")

    resume = profile.get("resume_path")
    if not resume or not Path(resume).is_file():
        print(f"⚠ resume_path in profile.yaml not found ({resume!r}) - resume uploads will be left for you.")
        resume = None

    answers, custom = build_answers(profile), compile_custom(profile)
    counts = {"opened": 0, "applied": 0}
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
                materials = Materials(job, profile, writer, _folder(job, out_dir))
                try:
                    open_application(page, job.get("apply_url") or job["url"])
                except Exception as exc:  # noqa: BLE001
                    print(f"  could not open the page ({type(exc).__name__}); it may still be loading.")
                counts["opened"] += 1
                materials.page_text = _page_text(page)
                choice = "f"
                while choice == "f":
                    report = fill_page(
                        page,
                        answers,
                        custom=custom,
                        resume=resume,
                        cover_letter_text=materials.cover_letter_text,
                        cover_letter_file=materials.cover_letter_file,
                        ai_answer=materials.answer if materials.writer else None,
                    )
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
    return counts
