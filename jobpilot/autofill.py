"""Open application forms in a real browser and pre-fill them from profile.yaml.

Design rules (on purpose):
  * It never presses Submit. You review every form and submit it yourself.
  * It never ticks consent / certification / "I agree" boxes; those are listed for you to handle.
  * It only fills empty fields, and outlines what it touched: green = filled from your profile,
    purple = drafted by AI (read it!), orange = required but left for you.

Built for Greenhouse-, Lever- and Ashby-style forms and plain HTML forms, including forms embedded
in iframes. Multi-step sites (e.g. Workday) work page by page: move to the next step, press `f` to fill again.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from jobpilot.models import norm

log = logging.getLogger(__name__)

GREEN, PURPLE, ORANGE = "#16a34a", "#7c3aed", "#ea580c"

# Collects every fillable control in a frame with the best human-readable question for it.
SCAN_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const shown = (el) => {
    if (el.type === 'file') return true;                       // usually hidden behind a styled button
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    if (s.visibility === 'hidden' || s.display === 'none') return false;
    if (el.type === 'radio' || el.type === 'checkbox') return true;  // often visually replaced
    return r.width > 0 && r.height > 0;
  };
  // Label text without the text of controls nested inside it (e.g. a <select>'s options).
  const labelText = (el) => {
    if (!el) return '';
    const copy = el.cloneNode(true);
    copy.querySelectorAll('select, option, textarea, input, [role=listbox], [role=option], script, style').forEach((n) => n.remove());
    return clean(copy.textContent);
  };
  const byIds = (ids) => clean((ids || '').split(/\s+/).map((i) => labelText(document.getElementById(i))).join(' '));
  const ownLabel = (el) => {
    const parts = new Set();
    if (el.labels) for (const l of el.labels) parts.add(labelText(l));
    parts.add(byIds(el.getAttribute('aria-labelledby')));
    parts.add(clean(el.getAttribute('aria-label')));
    return clean([...parts].filter(Boolean).join(' '));
  };
  const nearbyLabel = (el) => {
    let node = el.parentElement;
    for (let i = 0; i < 5 && node; i++, node = node.parentElement) {
      for (const c of node.querySelectorAll('label, legend, [class*="label" i], [class*="question" i], h3, h4, p, span, div')) {
        if (c.contains(el) || c.querySelector('input, select, textarea')) continue;
        const t = labelText(c);
        if (t && t.length < 400) return t;
      }
    }
    return '';
  };
  const groupLabel = (el) => {
    const fs = el.closest('fieldset');
    if (fs) { const lg = fs.querySelector('legend'); if (lg && labelText(lg)) return labelText(lg); }
    const grp = el.closest('[role=radiogroup], [role=group]');
    if (grp) {
      const t = clean((grp.getAttribute('aria-label') || '') + ' ' + byIds(grp.getAttribute('aria-labelledby')));
      if (t) return t;
    }
    let node = el.parentElement;
    for (let i = 0; i < 6 && node; i++, node = node.parentElement) {
      const sel = el.name ? `input[name="${CSS.escape(el.name)}"]` : `input[type="${el.type}"]`;
      if (node.querySelectorAll(sel).length > 1 || i >= 3) {
        for (const c of node.querySelectorAll('label, legend, [class*="label" i], [class*="question" i], h3, h4, p, span, div')) {
          if (c.querySelector('input') || c.closest('label') || c.contains(el)) continue;
          const t = labelText(c);
          if (t && t.length < 400) return t;
        }
      }
    }
    return '';
  };
  const out = [];
  let n = 0;
  for (const el of document.querySelectorAll('input, textarea, select')) {
    const type = (el.tagName === 'INPUT' ? (el.getAttribute('type') || 'text') : el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'password'].includes(type)) continue;
    if (el.disabled || (el.readOnly && el.getAttribute('role') !== 'combobox')) continue;
    if (!shown(el)) continue;
    const jh = (el.getAttribute('data-jh') || ('jh' + (n++) + '_' + Math.random().toString(36).slice(2, 6)));
    el.setAttribute('data-jh', jh);
    const own = ownLabel(el);
    const label = own || nearbyLabel(el);
    out.push({
      jh, tag: el.tagName.toLowerCase(), type, role: el.getAttribute('role') || '',
      name: el.name || '', el_id: el.id || '', label,
      group: (type === 'radio' || type === 'checkbox') ? groupLabel(el) : '',
      placeholder: el.getAttribute('placeholder') || '',
      required: !!(el.required || el.getAttribute('aria-required') === 'true' || /[*✱]\s*$/.test(label)),
      value: (type === 'radio' || type === 'checkbox') ? '' : (el.value || ''),
      checked: !!el.checked,
      options: el.tagName === 'SELECT' ? [...el.options].map((o) => clean(o.text)) : [],
      selected: el.tagName === 'SELECT' ? el.selectedIndex : -1,
    });
  }
  return out;
}
"""

MARK_JS = r"""
(pairs) => {
  for (const [jh, color] of pairs) {
    const el = document.querySelector(`[data-jh="${jh}"]`);
    if (!el) continue;
    let target = el;
    if (el.type === 'radio' || el.type === 'checkbox' || el.type === 'file') target = el.closest('label, fieldset, div') || el;
    else if (el.getAttribute('role') === 'combobox') target = el.closest('[class*="control" i], [class*="container" i]') || el;
    target.style.outline = `2px solid ${color}`;
    target.style.outlineOffset = '2px';
    target.style.borderRadius = target.style.borderRadius || '4px';
  }
}
"""

# (answer key, regex, field kinds) - first match wins, so order matters.
# kinds: text = short input, long = textarea, choice = select/radio/checkbox group/combobox, file = upload
RULES: list[tuple[str, str, set[str]]] = [
    ("resume", r"resume|r[ée]sum[ée]|\bcv\b|curriculum vitae", {"file"}),
    ("cover_letter", r"cover\s*letter|motivation(al)?\s+letter", {"file", "long"}),
    ("first_name", r"first\s*name|given\s*name|forename", {"text"}),
    ("last_name", r"last\s*name|surname|family\s*name", {"text"}),
    ("preferred_name", r"preferred\s*(first\s*)?name|nick\s*name", {"text"}),
    ("email", r"e-?mail", {"text"}),
    ("phone", r"phone|mobile|\bcell\b|telephone", {"text"}),
    ("linkedin", r"linked\s*in", {"text"}),
    ("github", r"git\s*hub", {"text"}),
    ("website", r"website|portfolio|personal\s*(site|url|page)|other\s*(url|link|website)|\burl\b", {"text"}),
    ("school", r"\bschool\b|university|college|institution", {"text", "choice"}),
    ("degree", r"\bdegree\b", {"text", "choice"}),
    ("major", r"\bmajor\b|discipline|field\s*of\s*study|area\s*of\s*study|concentration", {"text", "choice"}),
    ("graduation", r"graduat|class\s*of|expected\s*(completion|grad)", {"text", "choice"}),
    ("gpa", r"\bgpa\b|grade\s*point", {"text", "choice"}),
    ("full_name", r"^(full\s+|legal\s+|your\s+)?name$|\bfull\s+name\b|\blegal\s+name\b", {"text"}),
    (
        "location",
        r"^location$|current\s*location|\bcity\b|where\s+are\s+you\s+(currently\s+)?(based|located)|location\s*\(city",
        {"text", "choice"},
    ),
    ("current_company", r"current\s*(company|employer)|^company$|^org$|^organi[sz]ation$", {"text"}),
    ("current_title", r"current\s*(job\s*)?(title|role|position)", {"text"}),
    ("pronouns", r"pronoun", {"text", "choice"}),
    (
        "auth_without_sponsorship",
        r"authori[sz]ed.*without.*sponsor|without\s+(the\s+need\s+(for|of)\s+)?(visa\s+)?sponsor",
        {"choice", "text"},
    ),
    ("sponsorship", r"sponsor|\bvisa\b|h-?1b", {"choice", "text"}),
    (
        "work_authorized",
        r"authori[sz]ed\s+to\s+work|legally\s+(authorized|eligible|able|permitted)|eligible\s+to\s+work|work\s+authori[sz]ation|right\s+to\s+work",
        {"choice", "text"},
    ),
    ("relocate", r"relocat", {"choice", "text"}),
    ("over_18", r"\b18\b.*(years|older|age)|at\s+least\s+18|eighteen", {"choice"}),
    (
        "start_date",
        r"start\s*date|available\s+to\s+start|earliest.*start|when\s+can\s+you\s+start|availability",
        {"text", "choice"},
    ),
    ("salary", r"salary|compensation|pay\s+expectation|desired\s+pay", {"text"}),
    (
        "hear_about",
        r"how\s+did\s+you\s+(hear|find|learn)|where\s+did\s+you\s+(hear|find|learn)|referral\s+source|^source$",
        {"text", "choice"},
    ),
    ("hispanic", r"hispanic|latin[oax]", {"choice"}),
    ("gender", r"\bgender\b|\bsex\b", {"choice"}),
    ("race", r"\brace\b|ethnic", {"choice"}),
    ("veteran", r"veteran|armed\s+forces|military", {"choice"}),
    ("disability", r"disabilit", {"choice"}),
]
COMPILED_RULES = [(key, re.compile(rx, re.I), kinds) for key, rx, kinds in RULES]

CONSENT = re.compile(
    r"\b(agree|consent|acknowledge|certify|attest|accept|privacy|terms|confirm|true and (complete|accurate))\b",
    re.I,
)
DECLINE = re.compile(
    r"decline|prefer\s+not|not\s+(wish|want)\s+to|don.?t\s+wish|choose\s+not|not\s+to\s+(say|answer|disclose|self|identify)|rather\s+not",
    re.I,
)
PLACEHOLDER = re.compile(r"^\s*(select|choose|please\s+select|--|—|-)\b|^\s*$", re.I)
QUESTION = re.compile(
    r"\?\s*$|^(why|what|how|tell|describe|explain|share|briefly|please\s+(describe|explain|share|tell|provide))\b",
    re.I,
)


def _clean_question(text: str) -> str:
    text = re.sub(r"[*✱]|\((required|optional)\)", " ", text or "", flags=re.I)
    return " ".join(text.split()).strip()


def _humanize(name: str) -> str:
    return " ".join(
        re.sub(r"([a-z])([A-Z])", r"\1 \2", re.sub(r"[\[\]_\-.]+", " ", name or "")).split()
    ).lower()


@dataclass
class Field:
    frame: object
    jh: str
    tag: str
    type: str
    role: str
    name: str
    el_id: str
    label: str
    group: str
    placeholder: str
    required: bool
    value: str
    checked: bool
    options: list[str]
    selected: int

    @property
    def kind(self) -> str:
        if self.type == "file":
            return "file"
        if self.tag == "textarea":
            return "long"
        if self.tag == "select":
            return "select"
        if self.type in ("radio", "checkbox"):
            return self.type
        if self.role == "combobox":
            return "combobox"
        if self.type in ("text", "email", "tel", "url", "search", "number", "input"):
            return "text"
        return "other"

    @property
    def rule_kind(self) -> str:
        return {"select": "choice", "combobox": "choice", "radio": "choice", "checkbox": "choice"}.get(
            self.kind, self.kind
        )

    @property
    def question(self) -> str:
        q = self.group if self.kind in ("radio", "checkbox") and self.group else self.label
        return _clean_question(q or self.placeholder or _humanize(self.name or self.el_id))

    @property
    def hints(self) -> str:
        return " ".join(filter(None, [self.placeholder.lower(), _humanize(self.name), _humanize(self.el_id)]))

    @property
    def locator(self):
        return self.frame.locator(f'[data-jh="{self.jh}"]')

    @property
    def is_empty(self) -> bool:
        if self.kind == "select":
            return self.selected <= 0 or PLACEHOLDER.match(
                self.options[self.selected] if self.options else ""
            )
        return not self.value.strip()


@dataclass
class FillReport:
    filled: list[tuple[str, str]] = field(default_factory=list)
    drafted: list[str] = field(default_factory=list)
    attention: list[str] = field(default_factory=list)
    uploaded: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"  ✓ filled {len(self.filled)} field(s)"
            + (f", uploaded {', '.join(self.uploaded)}" if self.uploaded else "")
        ]
        if self.drafted:
            lines.append(f"  ✎ AI drafted {len(self.drafted)} answer(s) - read and edit them (purple):")
            lines += [f"      - {q[:90]}" for q in self.drafted]
        if self.attention:
            lines.append(f"  ! {len(self.attention)} field(s) need you (orange):")
            lines += [f"      - {q[:90]}" for q in dict.fromkeys(self.attention)]
        return "\n".join(lines)


def build_answers(profile: dict) -> dict[str, str]:
    def s(key: str, default: str = "") -> str:
        value = profile.get(key)
        return default if value in (None, "") else str(value).strip()

    def truthy(key: str, default: bool) -> bool:
        value = profile.get(key, default)
        return value if isinstance(value, bool) else str(value).strip().lower() in ("yes", "true", "y", "1")

    authorized = truthy("work_authorized", True)
    sponsor = truthy("needs_sponsorship", False)
    eeo = profile.get("eeo") or {}
    first, last = s("first_name"), s("last_name")
    return {
        "first_name": first,
        "last_name": last,
        "full_name": f"{first} {last}".strip(),
        "preferred_name": s("preferred_name", first),
        "email": s("email"),
        "phone": s("phone"),
        "linkedin": s("linkedin"),
        "github": s("github"),
        "website": s("website", s("github")),
        "location": s("location"),
        "school": s("school"),
        "degree": s("degree"),
        "major": s("major"),
        "graduation": s("graduation"),
        "gpa": s("gpa"),
        "current_company": s("current_company"),
        "current_title": s("current_title"),
        "pronouns": s("pronouns"),
        "work_authorized": "Yes" if authorized else "No",
        "sponsorship": "Yes" if sponsor else "No",
        "auth_without_sponsorship": "Yes" if authorized and not sponsor else "No",
        "relocate": "Yes" if truthy("willing_to_relocate", True) else "No",
        "over_18": "Yes" if truthy("over_18", True) else "No",
        "start_date": s("available_from"),
        "salary": s("salary_expectation"),
        "hear_about": s("how_did_you_hear"),
        "gender": str(eeo.get("gender") or "Decline"),
        "race": str(eeo.get("race") or "Decline"),
        "hispanic": str(eeo.get("hispanic") or "Decline"),
        "veteran": str(eeo.get("veteran") or "Decline"),
        "disability": str(eeo.get("disability") or "Decline"),
    }


def compile_custom(profile: dict) -> list[tuple[re.Pattern, str]]:
    out = []
    for item in profile.get("custom_answers") or []:
        if isinstance(item, dict) and item.get("match") and item.get("answer") is not None:
            try:
                out.append((re.compile(str(item["match"]), re.I), str(item["answer"])))
            except re.error as exc:
                log.warning("Ignoring invalid custom_answers regex %r: %s", item["match"], exc)
    return out


def resolve(f: Field, answers: dict, custom: list[tuple[re.Pattern, str]]) -> tuple[str | None, str]:
    """Return (answer, rule key) for a field. A matched rule with no profile value returns (None, key)."""
    question = f.question
    for pattern, answer in custom:
        if pattern.search(question):
            return answer, "custom"
    kind = f.rule_kind
    for text in (question.lower(), f.hints):
        if not text:
            continue
        for key, pattern, kinds in COMPILED_RULES:
            if kind in kinds and pattern.search(text):
                return (answers.get(key) or None), key
    return None, ""


def pick_option(options: list[str], answer: str) -> int | None:
    """Pick the option that best matches an answer ("Yes", "Decline", "Computer Science", ...)."""
    a = norm(answer)
    if not a:
        return None
    candidates = [(i, norm(o)) for i, o in enumerate(options) if o and not PLACEHOLDER.match(o)]
    if a == "decline" or DECLINE.search(answer):
        for i, o in candidates:
            if DECLINE.search(o):
                return i
        return None
    if a in ("yes", "no"):
        for i, o in candidates:
            if o == a or o.startswith(a + " "):
                return i
        return None
    for test in (
        lambda o: o == a,
        lambda o: o.startswith(a),
        lambda o: len(a) >= 2 and a in o,
        lambda o: len(o) >= 3 and o in a,
    ):
        for i, o in candidates:
            if test(o):
                return i
    return None


def scan(page) -> list[Field]:
    fields: list[Field] = []
    for frame in page.frames:
        try:
            items = frame.evaluate(SCAN_JS)
        except Exception as exc:  # noqa: BLE001 - detached / restricted frames
            log.debug("skipping frame %s: %s", frame.url, exc)
            continue
        fields += [Field(frame=frame, **item) for item in items]
    return fields


def _fill_combobox(f: Field, answer: str) -> bool:
    loc = f.locator
    options = f.frame.locator('[role="option"]')
    try:
        loc.click(timeout=3000)
        f.frame.wait_for_timeout(300)
        idx = pick_option([t.strip() for t in options.all_inner_texts()], answer)
        if idx is None:  # long or async lists (e.g. schools): type to filter
            loc.fill(answer[:60])
            f.frame.wait_for_timeout(900)
            idx = pick_option([t.strip() for t in options.all_inner_texts()], answer)
        if idx is None:
            loc.press("Escape")
            return False
        options.nth(idx).click(timeout=3000)
        return True
    except Exception as exc:  # noqa: BLE001
        log.debug("combobox %s failed: %s", f.question, exc)
        return False


def _check(f: Field) -> bool:
    try:
        f.locator.check(force=True, timeout=3000)
        return True
    except Exception:  # noqa: BLE001 - styled inputs: click the label instead
        try:
            f.frame.locator(f'label[for="{f.el_id}"]').first.click(
                timeout=2000
            ) if f.el_id else f.locator.click(force=True)
            return True
        except Exception:  # noqa: BLE001
            return False


def set_value(f: Field, answer: str) -> bool:
    try:
        if f.kind == "select":
            idx = pick_option(f.options, answer)
            if idx is None:
                return False
            f.locator.select_option(index=idx, timeout=3000)
            return True
        if f.kind == "combobox":
            return _fill_combobox(f, answer)
        if f.kind in ("text", "long"):
            f.locator.fill(answer, timeout=3000)
            return True
    except Exception as exc:  # noqa: BLE001
        log.debug("could not set %s: %s", f.question, exc)
    return False


def fill_page(
    page,
    answers: dict,
    *,
    custom: list[tuple[re.Pattern, str]] = (),
    resume: str | None = None,
    cover_letter_text: Callable[[], str] | None = None,
    cover_letter_file: Callable[[], str] | None = None,
    ai_answer: Callable[[str, int], str] | None = None,
    max_ai: int = 6,
) -> FillReport:
    """Fill every empty field we can answer. Returns what was done and what still needs a human."""
    report = FillReport()
    marks: dict[object, list[list[str]]] = {}
    ai_calls = 0

    def mark(f: Field, color: str):
        marks.setdefault(f.frame, []).append([f.jh, color])

    fields = scan(page)
    groups: dict[tuple, list[Field]] = {}
    singles: list[Field] = []
    for f in fields:
        if f.kind in ("radio", "checkbox"):
            groups.setdefault((id(f.frame), f.name or f.group or f.jh), []).append(f)
        else:
            singles.append(f)

    for f in singles:
        question = f.question
        if f.kind == "file":
            if f.value:
                continue
            answer, key = resolve(f, answers, custom)
            path = (
                resume
                if key == "resume"
                else (cover_letter_file() if key == "cover_letter" and cover_letter_file else None)
            )
            if path and Path(path).is_file():
                try:
                    f.locator.set_input_files(path, timeout=5000)
                    report.uploaded.append(Path(path).name)
                    mark(f, GREEN)
                    continue
                except Exception as exc:  # noqa: BLE001
                    log.debug("upload failed for %s: %s", question, exc)
            if f.required or key == "resume":
                report.attention.append(question or "file upload")
                mark(f, ORANGE)
            continue

        if f.kind == "other" or not f.is_empty:
            continue

        answer, key = resolve(f, answers, custom)
        color = GREEN
        if key == "cover_letter" and f.kind == "long" and cover_letter_text:
            answer, color = cover_letter_text(), PURPLE
            report.drafted.append(question or "cover letter")
        elif (
            answer is None
            and not key
            and ai_answer
            and ai_calls < max_ai
            and question
            and QUESTION.search(question)
        ):
            if f.kind == "long" or (f.kind == "text" and f.required and len(question) > 25):
                try:
                    answer = ai_answer(question, 150 if f.kind == "long" else 25)
                    ai_calls += 1
                    color = PURPLE
                    report.drafted.append(question)
                except Exception as exc:  # noqa: BLE001 - AI is best-effort
                    log.warning("AI could not draft %r: %s", question[:60], exc)
                    answer = None

        if answer and set_value(f, answer):
            report.filled.append((question, answer[:60]))
            mark(f, color)
        elif f.required or answer:
            report.attention.append(question)
            mark(f, ORANGE)

    for members in groups.values():
        if any(m.checked for m in members):
            continue
        first = members[0]
        question = first.question
        required = any(m.required for m in members)
        single_box = len(members) == 1 and first.kind == "checkbox"
        answer, key = resolve(first, answers, custom)
        if single_box:
            # A lone checkbox is usually consent/certification: only tick it if YOU wrote a custom answer.
            label = first.label or question
            box_answer = next((a for pattern, a in custom if pattern.search(label)), None)
            if box_answer is None and key == "custom":
                box_answer = answer
            if norm(box_answer or "") in ("yes", "true", "checked") and _check(first):
                report.filled.append((label, "checked"))
                mark(first, GREEN)
            elif required or CONSENT.search(label):
                report.attention.append(label)
                mark(first, ORANGE)
            continue
        idx = pick_option([m.label for m in members], answer) if answer else None
        if idx is not None and _check(members[idx]):
            report.filled.append((question, members[idx].label[:60]))
            mark(members[idx], GREEN)
        elif required or answer:
            report.attention.append(question)
            for m in members:
                mark(m, ORANGE)

    for frame, pairs in marks.items():
        try:
            frame.evaluate(MARK_JS, pairs)
        except Exception:  # noqa: BLE001
            pass
    return report


# -- navigation ----------------------------------------------------------------------------------------
def application_url(url: str) -> str:
    """Jump straight to the form for ATSs that put it on a separate page."""
    parts = urlsplit(url)
    path = parts.path.rstrip("/")
    if parts.netloc.endswith("jobs.lever.co") and not path.endswith("/apply"):
        return f"{parts.scheme}://{parts.netloc}{path}/apply"
    if parts.netloc.endswith("jobs.ashbyhq.com") and not path.endswith("/application"):
        return f"{parts.scheme}://{parts.netloc}{path}/application"
    return url


def has_form(page) -> bool:
    for frame in page.frames:
        try:
            if frame.locator('input[type="email"], input[type="file"], textarea').count() > 0:
                return True
            if frame.locator('input[type="text"], input:not([type])').count() >= 3:
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def open_application(page, url: str) -> None:
    page.goto(application_url(url), wait_until="domcontentloaded", timeout=45000)
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:  # noqa: BLE001 - busy pages never go idle; that's fine
        pass
    if has_form(page):
        return
    apply = re.compile(r"^\s*apply(\s+(now|for\s+this\s+(job|role|position)|here|online))?\s*$", re.I)
    for role in ("link", "button"):
        target = page.get_by_role(role, name=apply)
        if target.count():
            try:
                href = target.first.get_attribute("href") if role == "link" else None
                if href and not href.startswith(("#", "javascript")):
                    page.goto(urljoin(page.url, href), wait_until="domcontentloaded")
                else:
                    target.first.click(timeout=5000)
                page.wait_for_load_state("domcontentloaded", timeout=15000)
                page.wait_for_timeout(1500)
            except Exception as exc:  # noqa: BLE001
                log.debug("apply button click failed: %s", exc)
            return


# -- submitting (only used by `jobpilot apply --auto-submit`) ----------------------------------------------
SUBMIT_RX = re.compile(
    r"^\s*(submit(\s+(my|your))?(\s+application)?|send(\s+(my|your))?\s+application|complete\s+application"
    r"|finish(\s+application)?)\s*[›»→>]?\s*$",
    re.I,
)
CONFIRM_RX = re.compile(
    r"thank(s| you)[^.!\n]{0,40}(for (applying|your application|submitting))"
    r"|application[^.!\n]{0,30}(has been|was)\s+(submitted|received)"
    r"|(we('ve| have)|has been) received your application|successfully (submitted|applied)"
    r"|application (submitted|received|complete)",
    re.I,
)
CONFIRM_URL = re.compile(r"confirm|thank|success|submitted|application-complete", re.I)

# A CAPTCHA the person has to solve: a visible challenge, or a visible "I'm not a robot" checkbox.
# (Invisible reCAPTCHA/hCaptcha that passes on its own is fine.) It is never bypassed.
CAPTCHA_JS = r"""
() => {
  // Solved already? (the widget stays on screen, but its response token is filled in)
  const token = document.querySelector(
    'textarea[name="g-recaptcha-response"], textarea[name="h-captcha-response"], input[name="cf-turnstile-response"]');
  if (token && token.value) return false;
  return [...document.querySelectorAll('iframe')].some((f) => {
    const src = f.src || '', r = f.getBoundingClientRect(), s = getComputedStyle(f);
    if (r.width < 10 || r.height < 10 || s.visibility === 'hidden' || s.display === 'none' || +s.opacity === 0) return false;
    if (/recaptcha\/(api2|enterprise)\/bframe|hcaptcha\.com.*frame=challenge|challenges\.cloudflare\.com/.test(src)) return true;
    return /recaptcha\/(api2|enterprise)\/anchor|hcaptcha\.com.*frame=checkbox/.test(src) && !/size=invisible/.test(src);
  });
}
"""
INVALID_JS = r"""
() => [...document.querySelectorAll('input, select, textarea')].some((e) =>
  e.getAttribute('aria-invalid') === 'true' || (e.willValidate && !e.checkValidity()))
"""


def _frames_eval(page, script: str) -> bool:
    for frame in page.frames:
        try:
            if frame.evaluate(script):
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def captcha_visible(page) -> bool:
    return _frames_eval(page, CAPTCHA_JS)


def _page_text(page) -> str:
    texts = []
    for frame in page.frames[:6]:
        try:
            texts.append(frame.locator("body").inner_text(timeout=2000))
        except Exception:  # noqa: BLE001
            continue
    return "\n".join(texts)


def find_submit_button(page):
    for frame in page.frames:
        try:
            buttons = frame.get_by_role("button", name=SUBMIT_RX)
            visible = [buttons.nth(i) for i in range(buttons.count()) if buttons.nth(i).is_visible()]
        except Exception:  # noqa: BLE001
            continue
        if visible:
            return visible[-1]  # the one at the bottom of the form
    return None


def _confirm_hits(page) -> set[str]:
    return {m.group(0).lower() for m in CONFIRM_RX.finditer(_page_text(page))}


def submit_application(page, timeout: float = 20.0, on_captcha: Callable[[], bool] | None = None) -> str:
    """Click Submit and wait for proof. Returns submitted | captcha | errors | no_button | unconfirmed.

    When a robot check appears, `on_captcha()` is called so a person can solve it in the browser; it returns
    True once they're done (then we continue) or False to give up on this job. It is never solved for you.
    """
    seen_before, url_before = _confirm_hits(page), page.url

    def confirmed() -> bool:
        if page.url != url_before and CONFIRM_URL.search(urlsplit(page.url).path):
            return True
        return bool(_confirm_hits(page) - seen_before)

    clicks = 0
    while True:
        if captcha_visible(page):
            if not (on_captcha and on_captcha()):
                return "captcha"
            if confirmed():  # solving it sometimes completes the submission by itself
                return "submitted"
            continue
        button = find_submit_button(page)
        if button is None:
            return "submitted" if clicks and confirmed() else "no_button"
        if clicks >= 2:
            return "unconfirmed"
        button.click(timeout=5000)
        clicks += 1
        for _ in range(int(timeout * 2)):
            page.wait_for_timeout(500)
            if confirmed():
                return "submitted"
            if captcha_visible(page):
                break  # back to the top: let the person solve it, then submit again
        else:
            return "errors" if _frames_eval(page, INVALID_JS) else "unconfirmed"
