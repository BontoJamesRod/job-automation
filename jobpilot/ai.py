"""Optional AI help (Claude): tailored cover letters and drafts for free-text application questions.

Everything it writes is grounded in profile.yaml + your resume, is saved under applications/, and is
shown to you in the browser before anything is submitted. Without the `anthropic` package or an API
key, jobpilot falls back to a simple cover-letter template and leaves open questions for you.
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path

try:
    import anthropic
except ImportError:  # optional dependency
    anthropic = None

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-5-5"
# Models that support the server-side refusal fallback (re-runs a declined request on a fallback model).
FALLBACK_MODELS = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM = """You help a job seeker write application materials, in the candidate's own voice: specific, \
warm, confident and plain-spoken. Avoid clichés ("I am writing to express my interest", "passionate", \
"synergy", "fast-paced environment") and avoid exaggeration.

Ground every claim in the candidate profile and resume provided. Never invent employers, projects, numbers, \
skills, dates or credentials that are not there. If the request needs a fact you don't have, write a clearly \
marked placeholder such as [ADD: start date] instead of guessing - the candidate reviews everything before \
submitting.

Return only the requested text: no preamble, no notes to the candidate, no markdown."""

PROFILE_KEYS = (
    "first_name",
    "last_name",
    "location",
    "school",
    "degree",
    "major",
    "graduation",
    "gpa",
    "current_company",
    "current_title",
    "linkedin",
    "github",
    "website",
    "available_from",
)


class AIUnavailable(RuntimeError):
    """AI can't be used at all in this session (package missing, no credentials)."""


class AIError(RuntimeError):
    """A single request failed; callers fall back to templates / leave the field for the user."""


def candidate_context(profile: dict) -> tuple[str, str | None]:
    """Return (text block describing the candidate, base64 resume PDF or None)."""
    lines = [f"{k.replace('_', ' ')}: {profile[k]}" for k in PROFILE_KEYS if profile.get(k)]
    if profile.get("skills"):
        lines.append("skills: " + ", ".join(map(str, profile["skills"])))
    if profile.get("summary"):
        lines.append(f"summary: {str(profile['summary']).strip()}")
    text = "\n".join(lines)

    pdf_b64 = None
    resume_text = ""
    for key in ("resume_text_path", "resume_path"):
        path = Path(profile.get(key) or "")
        if not profile.get(key) or not path.is_file():
            continue
        if path.suffix.lower() == ".pdf" and pdf_b64 is None and key == "resume_path":
            pdf_b64 = base64.standard_b64encode(path.read_bytes()).decode()
        elif path.suffix.lower() in (".txt", ".md"):
            resume_text = path.read_text(encoding="utf-8", errors="replace")[:20000]
            break
    if resume_text:
        text += f"\n\n<resume>\n{resume_text}\n</resume>"
        pdf_b64 = None  # text resume given explicitly; no need to send the PDF too
    return text, pdf_b64


class Writer:
    def __init__(self, profile: dict, model: str = DEFAULT_MODEL, effort: str = "medium", client=None):
        if client is None:
            if anthropic is None:
                raise AIUnavailable("AI features need the anthropic package: pip install 'job-autopilot[ai]'")
            try:
                client = anthropic.Anthropic()
            except anthropic.AnthropicError as exc:
                raise AIUnavailable(f"No Claude credentials found - set ANTHROPIC_API_KEY ({exc})") from exc
        self.client = client
        self.model = model or DEFAULT_MODEL
        self.effort = effort or "medium"
        self.profile = profile
        context, self.resume_pdf = candidate_context(profile)
        self.system = f"{SYSTEM}\n\n<candidate>\n{context}\n</candidate>"

    def _ask(self, prompt: str) -> str:
        content: list[dict] = []
        if self.resume_pdf:
            # Stable prefix (system + resume) is cached, so later requests in a session are cheaper.
            content.append(
                {
                    "type": "document",
                    "source": {"type": "base64", "media_type": "application/pdf", "data": self.resume_pdf},
                    "cache_control": {"type": "ephemeral"},
                }
            )
        content.append({"type": "text", "text": prompt})
        kwargs = {
            "model": self.model,
            "max_tokens": 16000,
            "output_config": {"effort": self.effort},
            "system": [{"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": content}],
        }
        try:
            if self.model in FALLBACK_MODELS:
                response = self.client.beta.messages.create(
                    betas=[FALLBACK_BETA], fallbacks="default", **kwargs
                )
            else:
                response = self.client.messages.create(**kwargs)
        except Exception as exc:
            if anthropic is not None:
                if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
                    raise AIUnavailable("Claude rejected the API key - check ANTHROPIC_API_KEY") from exc
                if isinstance(exc, anthropic.NotFoundError):
                    raise AIUnavailable(
                        f"Model {self.model!r} not found - check `ai.model` in config.yaml"
                    ) from exc
                if isinstance(exc, anthropic.RateLimitError):
                    raise AIError("rate limited by the Claude API - try again in a minute") from exc
                if isinstance(exc, anthropic.APIStatusError):
                    raise AIError(f"Claude API error {exc.status_code}: {exc.message}") from exc
                if isinstance(exc, anthropic.APIConnectionError):
                    raise AIError("could not reach the Claude API (network)") from exc
            raise

        if response.stop_reason == "refusal":
            raise AIError("Claude declined this request")
        text = "".join(block.text for block in response.content if block.type == "text").strip()
        if not text:
            raise AIError(f"empty response (stop_reason={response.stop_reason})")
        return text

    def cover_letter(self, job: dict, page_text: str = "") -> str:
        description = (job.get("description") or page_text or "")[:12000]
        return self._ask(
            "Write a cover letter for this role.\n\n"
            f"<job>\nCompany: {job.get('company', '')}\nTitle: {job.get('title', '')}\n"
            f"Location: {job.get('location', '')}\nPosting:\n{description}\n</job>\n\n"
            "3-4 short paragraphs, 250-350 words. Open with why this specific role and company; connect two or "
            "three concrete experiences from the resume to what the posting asks for; close with a brief, "
            'confident call to action. Start with "Dear Hiring Team," and sign off with the candidate\'s name. '
            "Plain text."
        )

    def answer(self, question: str, job: dict, page_text: str = "", max_words: int = 150) -> str:
        description = (job.get("description") or page_text or "")[:8000]
        return self._ask(
            "Draft the candidate's answer to this job application question.\n\n"
            f"<job>\nCompany: {job.get('company', '')}\nTitle: {job.get('title', '')}\nPosting:\n{description}\n</job>\n\n"
            f"<question>{question}</question>\n\n"
            f"Answer in the first person in at most {max_words} words. Be specific to this company and role. "
            "If the question asks for a fact that isn't in the profile or resume (dates, numbers, yes/no "
            "eligibility), use an [ADD: ...] placeholder for it."
        )


def template_cover_letter(profile: dict, job: dict) -> str:
    """Used when AI isn't available. Edit the [ADD] line before submitting."""
    name = f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip() or "[ADD: your name]"
    company = job.get("company") or "your company"
    study = ""
    if profile.get("major") and profile.get("school"):
        grad = f" (graduating {profile['graduation']})" if profile.get("graduation") else ""
        study = f" I'm studying {profile['major']} at {profile['school']}{grad}, and this role fits the work I want to do."
    summary = str(profile.get("summary") or "").strip() or (
        "[ADD: 2-3 sentences about your most relevant project or experience and the result you achieved.]"
    )
    contact = " · ".join(str(profile[k]) for k in ("email", "phone") if profile.get(k))
    return (
        f"Dear Hiring Team,\n\n"
        f"I'm excited to apply for the {job.get('title') or 'open'} position at {company}.{study}\n\n"
        f"{summary}\n\n"
        f"I'd welcome the chance to bring that experience to {company}. Thank you for your time and consideration.\n\n"
        f"Best regards,\n{name}\n{contact}".rstrip()
    )
