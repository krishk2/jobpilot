"""Paths + JSON-backed config files (profile, sources, settings) living in ./data."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("JOBPILOT_DATA", ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "jobpilot.db"
RESUME_DIR = DATA_DIR / "resume"
RESUME_DIR.mkdir(exist_ok=True)

DEFAULT_PROFILE: dict[str, Any] = {
    "personal": {
        "first_name": "", "last_name": "", "email": "", "phone": "", "phone_country_code": "+91",
        "address": "", "city": "", "state": "", "country": "India", "zip": "",
        "linkedin": "", "github": "", "portfolio": "", "leetcode": "",
        "gender": "", "pronouns": "", "date_of_birth": "", "nationality": "",
    },
    "education": [
        {"school": "", "degree": "B.Tech", "major": "Computer Science", "start_year": "", "end_year": "", "gpa": "", "gpa_scale": "10"}
    ],
    "graduation_year": None,
    "total_experience_years": 0,
    "current_company": "",
    "current_title": "",
    "experience": [
        {"company": "", "title": "", "start": "", "end": "", "location": "", "bullets": []}
    ],
    "skills": [],
    "projects": [
        {"name": "", "tech": [], "link": "", "bullets": []}
    ],
    "certifications": [],
    "summary": "",
    "resume_text": "",
    "resume_file": "",
    "preferences": {
        "roles": ["software engineer", "sde", "backend", "full stack", "developer"],
        "locations": ["India", "Remote"],
        "remote_ok": True,
        "job_types": ["full-time", "internship"],
        "exclude_title_keywords": ["senior", "sr.", "staff", "principal", "lead", "manager", "director", "architect", "vp"],
        "must_have_keywords": [],
        "max_required_experience": None,
    },
    "answers": {
        "work_authorization": "Yes",
        "require_sponsorship": "No",
        "willing_to_relocate": "Yes",
        "notice_period": "Immediate",
        "current_ctc": "",
        "expected_ctc": "",
        "how_did_you_hear": "LinkedIn",
        "earliest_start_date": "",
        "disability": "Prefer not to say",
        "veteran": "I am not a protected veteran",
        "ethnicity": "Prefer not to say",
    },
    "custom_answers": [
        {"match": "why do you want to work", "answer": ""},
    ],
}

DEFAULT_SOURCES: dict[str, Any] = {
    "greenhouse": ["stripe", "databricks"],
    "lever": ["palantir"],
    "ashby": ["ramp"],
    "smartrecruiters": [],
    "workday": ["https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite"],
    "keka": [],
    "search": {
        "enabled": True,
        "sites": ["linkedin", "indeed", "naukri", "glassdoor", "google"],
        "terms": ["software engineer", "sde 1", "new grad software engineer", "software engineer intern", "sde intern"],
        "locations": ["India"],
        "country_indeed": "India",
        "hours_old": 72,
        "results_per_site": 25,
    },
    "workday_search_text": "software engineer",
    "title_must_match_any": ["software", "engineer", "developer", "sde", "backend", "frontend", "full stack", "fullstack", "ml", "data", "intern", "graduate"],
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "anthropic_api_key": "",
    "model": "claude-opus-5-5",
    "refresh_hours": 6,
    "auto_refresh": True,
    "estimate_deadline_days": 30,
    # Eligibility screening
    "skip_ineligible_on_fetch": True,   # don't even store jobs that clearly need more experience / other batches
    "ai_screen_on_fetch": False,        # let AI read JDs the rules can't decide (free with Groq)
    "ai_screen_max_per_run": 20,
    # AI providers
    "ai_provider": "auto",              # auto | claude | groq
    "groq_api_key": "",
    "groq_model": "llama-3.3-70b-versatile",
    # Job-alert emails (Gmail: imap.gmail.com + an App Password, read-only access to one label)
    "email_enabled": False,
    "email_imap_host": "imap.gmail.com",
    "email_user": "",
    "email_app_password": "",
    "email_label": "JobPilot",
    "email_poll_minutes": 5,
    "email_lookback_days": 7,
}


def _path(name: str) -> Path:
    return DATA_DIR / f"{name}.json"


def _merge(default: Any, current: Any) -> Any:
    """Fill keys missing from `current` with defaults (dicts only, non-destructive)."""
    if isinstance(default, dict) and isinstance(current, dict):
        out = dict(current)
        for k, v in default.items():
            out[k] = _merge(v, current[k]) if k in current else copy.deepcopy(v)
        return out
    return current


def load(name: str) -> dict[str, Any]:
    default = {"profile": DEFAULT_PROFILE, "sources": DEFAULT_SOURCES, "settings": DEFAULT_SETTINGS}[name]
    p = _path(name)
    if p.exists():
        try:
            return _merge(default, json.loads(p.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            pass
    data = copy.deepcopy(default)
    save(name, data)
    return data


def save(name: str, data: dict[str, Any]) -> None:
    tmp = _path(name).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_path(name))
