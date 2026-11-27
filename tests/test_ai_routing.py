"""Provider routing and the Groq client, against a mocked Groq API (no network, no keys)."""
import json

import httpx
import pytest

from jobpilot import config, groq_client, llm

ANALYSIS = {"title": "SDE I", "company": "Acme", "location": "Pune", "min_years_experience": 0, "max_years_experience": None,
            "eligible_graduation_years": [2026], "degree_levels": ["bachelors"], "application_deadline": None, "salary": None,
            "employment_type": "Full-time", "must_have_skills": ["Python"], "nice_to_have_skills": [], "students_only": False,
            "summary": "Entry-level SDE.", "red_flags": []}


def _set(**kw):
    s = config.load("settings")
    s.update(kw)
    config.save("settings", s)


def test_routing_auto(settings):
    _set(groq_api_key="", anthropic_api_key="")
    assert llm.provider_for("tailor") is None and not llm.available()
    _set(groq_api_key="gsk_x")
    assert llm.provider_for("screen") == "groq" and llm.provider_for("cover") == "groq"
    assert llm.provider_for("research") is None  # web research needs Claude
    _set(anthropic_api_key="sk-ant-x")
    assert llm.provider_for("screen") == "groq" and llm.provider_for("tailor") == "claude" and llm.provider_for("research") == "claude"
    _set(ai_provider="claude")
    assert llm.provider_for("screen") == "claude"


def test_research_without_claude_explains(settings):
    _set(groq_api_key="gsk_x", anthropic_api_key="")
    with pytest.raises(llm.LLMError, match="Claude"):
        llm.research({"title": "x", "company": "y"})


@pytest.fixture
def fake_groq(monkeypatch, settings):
    _set(groq_api_key="gsk_test", groq_model="retired-model", anthropic_api_key="", ai_provider="auto")
    calls = []

    def post(url, json=None, headers=None, timeout=None):
        calls.append(json["model"])
        req = httpx.Request("POST", url)
        if json["model"] == "retired-model":
            return httpx.Response(400, json={"error": {"message": "The model `retired-model` has been decommissioned"}}, request=req)
        if len(calls) == 2:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"error": {"message": "rate limit"}}, request=req)
        if len(calls) == 3:  # wrong shape: must trigger one repair round
            return httpx.Response(200, json={"choices": [{"message": {"content": '{"title": "SDE I"}'}}]}, request=req)
        return httpx.Response(200, json={"choices": [{"message": {"content": globals()["json"].dumps(ANALYSIS)}}]}, request=req)

    def get(url, headers=None, timeout=None):
        return httpx.Response(200, json={"data": [{"id": "whisper-large-v3"}, {"id": "llama-3.3-70b-versatile"}, {"id": "openai/gpt-oss-120b"}]},
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(groq_client.httpx, "post", post)
    monkeypatch.setattr(groq_client.httpx, "get", get)
    monkeypatch.setattr(groq_client.time, "sleep", lambda s: None)
    return calls


def test_groq_model_list_filters_non_chat(fake_groq):
    assert groq_client.list_models() == ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"]


def test_groq_recovers_from_retired_model_429_and_bad_json(fake_groq):
    a = llm.analyze_jd({"title": "SDE I", "company": "Acme", "description": "For 2026 graduates."}, task="screen")
    assert a["eligible_graduation_years"] == [2026]
    assert fake_groq == ["retired-model", "openai/gpt-oss-120b", "openai/gpt-oss-120b", "openai/gpt-oss-120b"]
    assert config.load("settings")["groq_model"] == "openai/gpt-oss-120b"
