"""AI features (Claude and/or Groq). Everything here is optional: the app works without any key.

Providers: Claude (Settings key or ANTHROPIC_API_KEY) and Groq (free tier; Settings key).
`ai_provider` setting: "auto" (Groq for quick structured tasks, Claude for writing-quality tasks,
whichever exists as fallback), "claude", or "groq". Web research needs Claude (it uses web search).
"""
from __future__ import annotations

import json
import os
from typing import Optional

import anthropic
from pydantic import BaseModel

from . import config, groq_client

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(RuntimeError):
    pass


def _settings() -> dict:
    return config.load("settings")


def claude_available() -> bool:
    return bool(_settings().get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


QUICK_TASKS = {"analyze", "screen", "parse_resume", "answer"}   # structured / short: Groq is good enough
QUALITY_TASKS = {"tailor", "cover"}                             # writing quality matters: prefer Claude


def provider_for(task: str) -> str | None:
    """Which provider runs `task`, or None if none is configured."""
    mode = _settings().get("ai_provider") or "auto"
    c, g = claude_available(), groq_client.available()
    if task == "research":
        return "claude" if c else None
    if mode == "claude":
        return "claude" if c else None
    if mode == "groq":
        return "groq" if g else None
    if task in QUICK_TASKS:
        return "groq" if g else ("claude" if c else None)
    return "claude" if c else ("groq" if g else None)


def available(task: str = "tailor") -> bool:
    return provider_for(task) is not None


def _client() -> anthropic.Anthropic:
    key = _settings().get("anthropic_api_key")
    if not claude_available():
        raise LLMError("No Anthropic API key. Add one in Settings (or set ANTHROPIC_API_KEY) to use AI features.")
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def _model() -> str:
    return _settings().get("model") or "claude-opus-5-5"


SYSTEM = (
    "You are a meticulous career assistant helping a job seeker (often a new grad in India) apply efficiently. "
    "Ground every claim in the provided job description and candidate profile. Never invent experience, "
    "employers, metrics, or skills the candidate does not have. When rewriting, rephrase truthfully using "
    "the job's vocabulary; if a metric is missing, leave a placeholder like [X%] rather than making one up."
)


def _call_errors(fn):
    def wrap(*a, **kw):
        try:
            return fn(*a, **kw)
        except anthropic.AuthenticationError:
            raise LLMError("Anthropic API key was rejected; check Settings.")
        except anthropic.RateLimitError:
            raise LLMError("Rate limited by the Anthropic API; try again in a minute.")
        except anthropic.BadRequestError as e:
            raise LLMError(f"Claude API rejected the request: {e.message}")
        except anthropic.APIStatusError as e:
            raise LLMError(f"Claude API error {e.status_code}: {e.message}")
        except anthropic.APIConnectionError:
            raise LLMError("Could not reach the Anthropic API (network).")
    return wrap


def _check(resp) -> None:
    if resp.stop_reason == "refusal":
        raise LLMError("Claude declined this request.")
    if resp.stop_reason == "max_tokens":
        raise LLMError("Response was cut off (max_tokens).")


def _need(task: str) -> str:
    prov = provider_for(task)
    if prov is None:
        if task == "research":
            raise LLMError("Web research needs a Claude API key (it uses Claude's web search). The research links still work without it.")
        raise LLMError("No AI key configured. Add a Claude or Groq API key in Sources & settings.")
    return prov


def _parse(prompt: str, schema: type[BaseModel], effort: str = "medium", max_tokens: int = 16000, task: str = "tailor") -> BaseModel:
    if _need(task) == "groq":
        try:
            return groq_client.parse(SYSTEM, _shrink(prompt), schema)
        except groq_client.GroqError as e:
            raise LLMError(str(e))
    return _claude_parse(prompt, schema, effort, max_tokens)


def _text(prompt: str, effort: str = "medium", max_tokens: int = 16000, task: str = "cover") -> str:
    if _need(task) == "groq":
        try:
            return groq_client.text(SYSTEM, _shrink(prompt))
        except groq_client.GroqError as e:
            raise LLMError(str(e))
    return _claude_text(prompt, effort, max_tokens)


def _shrink(prompt: str, limit: int = 24000) -> str:
    """Groq free tier has small tokens-per-minute limits; keep prompts to ~6k tokens."""
    if len(prompt) <= limit:
        return prompt
    head, tail = prompt[: limit - 4000], prompt[-4000:]  # keep the instructions at the end
    return head + "\n…[truncated]…\n" + tail


@_call_errors
def _claude_parse(prompt: str, schema: type[BaseModel], effort: str = "medium", max_tokens: int = 16000) -> BaseModel:
    resp = _client().beta.messages.parse(
        model=_model(), max_tokens=max_tokens, system=SYSTEM,
        betas=[FALLBACK_BETA], fallbacks="default",
        output_config={"effort": effort}, output_format=schema,
        messages=[{"role": "user", "content": prompt}],
    )
    _check(resp)
    if resp.parsed_output is None:
        raise LLMError("Claude returned no structured output.")
    return resp.parsed_output


@_call_errors
def _claude_text(prompt: str, effort: str = "medium", max_tokens: int = 16000) -> str:
    resp = _client().beta.messages.create(
        model=_model(), max_tokens=max_tokens, system=SYSTEM,
        betas=[FALLBACK_BETA], fallbacks="default", output_config={"effort": effort},
        messages=[{"role": "user", "content": prompt}],
    )
    _check(resp)
    return "".join(b.text for b in resp.content if b.type == "text").strip()


def _job_block(job: dict) -> str:
    return (f"<job>\nTitle: {job.get('title')}\nCompany: {job.get('company')}\nLocation: {job.get('location')}\n"
            f"URL: {job.get('url')}\n\n{(job.get('description') or '')[:30000]}\n</job>")


def _profile_block(profile: dict) -> str:
    slim = {k: v for k, v in profile.items() if k not in ("resume_file", "answers", "custom_answers", "personal")}
    slim["name"] = f"{profile['personal'].get('first_name', '')} {profile['personal'].get('last_name', '')}".strip()
    return f"<candidate>\n{json.dumps(slim, ensure_ascii=False, indent=1)[:40000]}\n</candidate>"


# ---------- JD analysis ----------
class JDAnalysis(BaseModel):
    title: str
    company: str
    location: str
    min_years_experience: Optional[float]
    max_years_experience: Optional[float]
    eligible_graduation_years: list[int]
    degree_levels: list[str]  # subset of bachelors / masters / phd
    application_deadline: Optional[str]  # YYYY-MM-DD
    salary: Optional[str]
    employment_type: Optional[str]
    must_have_skills: list[str]
    nice_to_have_skills: list[str]
    students_only: bool
    summary: str
    red_flags: list[str]


def analyze_jd(job: dict, task: str = "analyze") -> dict:
    jb = _job_block(job) if task != "screen" else _job_block({**job, "description": (job.get("description") or "")[:6000]})
    out = _parse(
        f"{jb}\n\nExtract structured requirements from this job posting. "
        "min/max_years_experience: the strictest overall requirement (null if not stated; 0 for fresher/new-grad roles). "
        "eligible_graduation_years: only years explicitly stated as eligible batches/graduation years "
        "(e.g. 'intended for 2026 and 2025 graduates only' -> [2025, 2026]). "
        "students_only: true only if the role requires being currently enrolled (e.g. internships for current students). "
        "degree_levels: values from [bachelors, masters, phd] that the posting accepts. "
        "application_deadline: only if the text states one, as YYYY-MM-DD. summary: 2-3 sentences on what the role does. "
        "red_flags: things like bond/service agreements, unpaid, very long hours, fees, vague role (empty if none).",
        JDAnalysis, effort="low", task=task,
    )
    return out.model_dump()


# ---------- Resume tailoring ----------
class ProjectFit(BaseModel):
    name: str
    relevance: int  # 0-100
    reason: str
    tailored_bullets: list[str]


class Tailoring(BaseModel):
    fit_score: int  # 0-100
    verdict: str
    strengths: list[str]
    gaps: list[str]
    missing_keywords: list[str]
    ats_tips: list[str]
    projects: list[ProjectFit]
    tailored_summary: str
    skills_to_highlight: list[str]


def tailor(profile: dict, job: dict, resume_text: str) -> dict:
    out = _parse(
        f"{_job_block(job)}\n\n{_profile_block(profile)}\n\n<resume_text>\n{resume_text[:20000]}\n</resume_text>\n\n"
        "Evaluate how well this candidate fits the job and tailor their resume for it.\n"
        "- fit_score: honest 0-100 fit as a hiring manager would judge it.\n"
        "- strengths / gaps: concrete, specific to this JD.\n"
        "- missing_keywords: JD keywords an ATS would look for that are absent from the resume (only ones the candidate could truthfully add, or flag as gaps).\n"
        "- ats_tips: specific edits to pass ATS screening for this JD.\n"
        "- projects: rank EVERY candidate project by relevance to this role; for the top 3, rewrite 2-4 resume bullets "
        "that emphasize the parts relevant to this JD (action verb first, JD vocabulary, keep facts truthful; use [X] placeholders for unknown numbers). "
        "For the rest, tailored_bullets may be empty.\n"
        "- tailored_summary: a 2-line resume summary for this role.\n"
        "- skills_to_highlight: ordered list for the Skills section.",
        Tailoring, effort="medium",
    )
    return out.model_dump()


def cover_letter(profile: dict, job: dict, tone: str = "professional, warm, concise") -> str:
    p = profile["personal"]
    return _text(
        f"{_job_block(job)}\n\n{_profile_block(profile)}\n\n"
        f"Write a cover letter ({tone}) for this job, under 300 words, addressed to the hiring team at {job.get('company')}. "
        "Open with a specific hook about the role/company (from the JD), connect 2-3 of the candidate's most relevant projects or "
        "experiences to the JD's needs, and close with a clear call to action. No clichés like 'I am writing to express my interest'. "
        f"Sign off as {p.get('first_name', '')} {p.get('last_name', '')}. Output only the letter text.",
        effort="medium",
    )


def answer_question(profile: dict, job: dict | None, question: str, max_words: int = 150) -> str:
    ctx = _job_block(job) if job else "<job>Unknown (answer generally)</job>"
    return _text(
        f"{ctx}\n\n{_profile_block(profile)}\n\nApplication form question: \"{question}\"\n\n"
        f"Write the candidate's answer in first person, under {max_words} words, specific and truthful to their profile. "
        "Output only the answer text.",
        effort="low", task="answer",
    )


# ---------- Resume -> profile ----------
class Edu(BaseModel):
    school: str
    degree: str
    major: str
    start_year: str
    end_year: str
    gpa: str


class Exp(BaseModel):
    company: str
    title: str
    start: str
    end: str
    location: str
    bullets: list[str]


class Proj(BaseModel):
    name: str
    tech: list[str]
    link: str
    bullets: list[str]


class Personal(BaseModel):
    first_name: str
    last_name: str
    email: str
    phone: str
    city: str
    state: str
    country: str
    linkedin: str
    github: str
    portfolio: str


class ParsedResume(BaseModel):
    personal: Personal
    education: list[Edu]
    graduation_year: Optional[int]
    total_experience_years: float
    current_company: str
    current_title: str
    experience: list[Exp]
    projects: list[Proj]
    skills: list[str]
    certifications: list[str]
    summary: str


def parse_resume(text: str) -> dict:
    out = _parse(
        f"<resume_text>\n{text[:30000]}\n</resume_text>\n\nConvert this resume into structured profile data. Copy bullets verbatim. "
        "total_experience_years: full-time experience only (internships count as 0 unless >6 months; 0 for students). "
        "Use empty strings for unknown fields.",
        ParsedResume, effort="low", task="parse_resume",
    )
    return out.model_dump()


# ---------- Web research (salary, tips, interview experiences) ----------
@_call_errors
def research(job: dict) -> dict:
    company, title, loc = job.get("company", ""), job.get("title", ""), job.get("location", "")
    _need("research")
    messages = [{"role": "user", "content": (
        f"Research this role for a job seeker: {title} at {company} ({loc}).\n"
        "Search Reddit (r/developersIndia, r/cscareerquestions, r/csMajors, etc.), Glassdoor, AmbitionBox, Levels.fyi, Blind and LeetCode Discuss. "
        "Produce a markdown brief with these sections:\n"
        "## Salary range (by level/location; cite sources, say if data is thin)\n"
        "## Hiring process & interview rounds\n## Tips from people who got in\n## Red flags / things to know\n"
        "Be concise and cite sources inline as links. Prefer posts from the last 2 years."
    )}]
    client = _client()
    tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 8}]
    for _ in range(4):  # resume server-side tool loop on pause_turn
        resp = client.beta.messages.create(
            model=_model(), max_tokens=16000, system=SYSTEM, tools=tools,
            betas=[FALLBACK_BETA], fallbacks="default", output_config={"effort": "medium"},
            messages=messages,
        )
        if resp.stop_reason != "pause_turn":
            break
        messages = [*messages, {"role": "assistant", "content": resp.content}]
    _check(resp)
    text, sources = [], {}
    for b in resp.content:
        if b.type == "text":
            text.append(b.text)
            for c in getattr(b, "citations", None) or []:
                if getattr(c, "url", None):
                    sources[c.url] = getattr(c, "title", c.url)
    return {"markdown": "".join(text).strip(), "sources": [{"url": u, "title": t} for u, t in sources.items()]}
