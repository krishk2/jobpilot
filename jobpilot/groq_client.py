"""Groq (free tier available) as an alternative AI provider: OpenAI-style chat completions over HTTPS.

Used for quick, structured tasks (JD screening, resume parsing, short answers), or for everything
when no Claude key is set. Free-tier limits are low (tokens/minute and per day), so inputs are kept short
and 429s are retried once using the server's retry-after.
"""
from __future__ import annotations

import json
import re
import time

import httpx
from pydantic import BaseModel, ValidationError

from . import config

BASE = "https://api.groq.com/openai/v1"
PREFERRED_MODELS = ["openai/gpt-oss-120b", "llama-3.3-70b-versatile", "moonshotai/kimi-k2-instruct", "qwen/qwen3-32b", "openai/gpt-oss-20b", "llama-3.1-8b-instant"]
NON_CHAT = ("whisper", "guard", "tts", "playai", "distil", "prompt-guard", "orpheus", "compound")


class GroqError(RuntimeError):
    pass


def _key() -> str:
    return (config.load("settings").get("groq_api_key") or "").strip()


def available() -> bool:
    return bool(_key())


def list_models() -> list[str]:
    r = httpx.get(f"{BASE}/models", headers={"Authorization": f"Bearer {_key()}"}, timeout=20)
    if r.status_code == 401:
        raise GroqError("Groq API key was rejected.")
    r.raise_for_status()
    ids = [m["id"] for m in r.json().get("data", []) if m.get("active", True)]
    return [i for i in ids if not any(x in i.lower() for x in NON_CHAT)]


def _pick_model() -> str:
    models = list_models()
    for m in PREFERRED_MODELS:
        if m in models:
            return m
    if not models:
        raise GroqError("No chat models available on this Groq account.")
    return models[0]


def _chat(messages: list[dict], json_mode: bool, max_tokens: int) -> str:
    s = config.load("settings")
    model = s.get("groq_model") or "llama-3.3-70b-versatile"
    body = {"model": model, "messages": messages, "max_tokens": max_tokens}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    for attempt in range(3):
        r = httpx.post(f"{BASE}/chat/completions", json=body, headers={"Authorization": f"Bearer {_key()}"}, timeout=120)
        if r.status_code == 200:
            return r.json()["choices"][0]["message"]["content"] or ""
        err = (r.json().get("error") or {}) if r.headers.get("content-type", "").startswith("application/json") else {}
        msg = err.get("message") or r.text[:200]
        if r.status_code == 401:
            raise GroqError("Groq API key was rejected; check Settings.")
        if r.status_code == 429 and attempt < 2:
            wait = float(r.headers.get("retry-after") or 10)
            if wait > 60:  # daily quota exhausted, don't hang
                raise GroqError(f"Groq free-tier limit reached ({msg[:120]}). Try later or use Claude.")
            time.sleep(wait + 0.5)
            continue
        if r.status_code in (400, 404) and ("model" in msg.lower() and ("decommission" in msg.lower() or "not exist" in msg.lower() or "not found" in msg.lower())) and attempt == 0:
            body["model"] = _pick_model()  # configured model retired: switch to a current one and remember it
            s["groq_model"] = body["model"]
            config.save("settings", s)
            continue
        raise GroqError(f"Groq error {r.status_code}: {msg}")
    raise GroqError("Groq request failed after retries.")


def parse(system: str, prompt: str, schema: type[BaseModel], max_tokens: int = 4096) -> BaseModel:
    schema_json = json.dumps(schema.model_json_schema(), separators=(",", ":"))
    messages = [
        {"role": "system", "content": system + "\nRespond with ONLY a JSON object that validates against this JSON Schema (no prose):\n" + schema_json},
        {"role": "user", "content": prompt},
    ]
    last_err = None
    for _ in range(2):
        out = _chat(messages, json_mode=True, max_tokens=max_tokens)
        try:
            return schema.model_validate_json(out)
        except ValidationError as e:
            last_err = e
            messages += [{"role": "assistant", "content": out},
                         {"role": "user", "content": f"That JSON did not match the schema: {str(e)[:800]}. Return the corrected JSON object only."}]
    raise GroqError(f"Groq returned invalid JSON: {str(last_err)[:200]}")


def text(system: str, prompt: str, max_tokens: int = 2048) -> str:
    out = _chat([{"role": "system", "content": system}, {"role": "user", "content": prompt}], json_mode=False, max_tokens=max_tokens)
    return re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip()  # some models emit reasoning tags
