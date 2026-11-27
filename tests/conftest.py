"""Point JobPilot at a throwaway data dir *before* any jobpilot module is imported
(config/db create their files at import time)."""
import os
import tempfile

os.environ["JOBPILOT_DATA"] = tempfile.mkdtemp(prefix="jobpilot-test-")
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)

import copy  # noqa: E402

import pytest  # noqa: E402

from jobpilot import config  # noqa: E402


@pytest.fixture
def profile():
    """A fresher profile: final-year student graduating next year, no full-time experience, India."""
    from datetime import date
    p = copy.deepcopy(config.DEFAULT_PROFILE)
    p["personal"].update(first_name="Test", last_name="Candidate", email="test@example.com", phone="+91 9000000000",
                         linkedin="https://linkedin.com/in/test", github="https://github.com/test")
    p.update(graduation_year=date.today().year + 1, total_experience_years=0,
             skills=["Python", "FastAPI", "SQL", "Docker", "LLMs", "RAG", "Embeddings"])
    p["education"] = [{"school": "Test University", "degree": "B.Tech", "major": "CSE", "start_year": "", "end_year": "", "gpa": "8.5", "gpa_scale": "10"}]
    p["projects"] = [
        {"name": "Search Engine", "tech": ["Python", "Qdrant", "BM25"], "link": "",
         "bullets": ["Built hybrid retrieval (dense + BM25) over 10k documents with embeddings in Qdrant."]},
        {"name": "Todo App", "tech": ["JavaScript", "CSS"], "link": "", "bullets": ["Made a todo list."]},
    ]
    return p


@pytest.fixture
def saved_profile(profile):
    config.save("profile", profile)
    return profile


@pytest.fixture
def settings():
    s = copy.deepcopy(config.DEFAULT_SETTINGS)
    config.save("settings", s)
    yield s
    config.save("settings", copy.deepcopy(config.DEFAULT_SETTINGS))
