"""Offline ATS-style scoring: JD keyword coverage + resume hygiene checks + project ranking.

This mimics what keyword-based ATS filters (and recruiters skimming) look for. Claude-powered
tailoring (llm.tailor) gives a deeper semantic read; this runs instantly on every job.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

# canonical -> aliases (all lowercase). Extend freely.
SKILLS: dict[str, list[str]] = {
    "python": [], "java": [], "javascript": ["js", "ecmascript"], "typescript": ["ts"], "c++": ["cpp"], "c#": ["csharp", ".net"],
    "c": [], "go": ["golang"], "rust": [], "kotlin": [], "swift": [], "scala": [], "ruby": [], "php": [], "r": [], "dart": [],
    "sql": ["mysql", "postgresql", "postgres", "sqlite", "t-sql", "pl/sql"], "nosql": ["mongodb", "mongo", "cassandra", "dynamodb", "couchbase"],
    "redis": [], "elasticsearch": ["elastic", "opensearch"], "kafka": [], "rabbitmq": [], "spark": ["pyspark"], "hadoop": [], "airflow": [],
    "react": ["react.js", "reactjs"], "next.js": ["nextjs"], "angular": [], "vue": ["vue.js", "vuejs"], "node.js": ["node", "nodejs"],
    "express": ["express.js"], "django": [], "flask": [], "fastapi": [], "spring": ["spring boot", "springboot"], "html": ["html5"], "css": ["css3", "tailwind", "sass"],
    "graphql": [], "rest api": ["rest", "restful", "rest apis", "apis"], "grpc": [], "microservices": ["microservice"], "system design": ["distributed systems", "scalable systems"],
    "aws": ["amazon web services", "ec2", "s3", "lambda"], "azure": [], "gcp": ["google cloud"], "docker": ["containers"], "kubernetes": ["k8s"],
    "terraform": [], "ci/cd": ["jenkins", "github actions", "gitlab ci", "cicd"], "linux": ["unix", "bash", "shell scripting"], "git": ["github", "version control"],
    "machine learning": ["ml"], "deep learning": ["dl", "neural networks"], "nlp": ["natural language processing"], "computer vision": ["cv", "opencv"],
    "pytorch": ["torch"], "tensorflow": ["keras"], "scikit-learn": ["sklearn"], "pandas": [], "numpy": [], "llm": ["llms", "large language models", "genai", "generative ai", "gpt", "claude", "gemini", "groq"],
    "rag": ["retrieval augmented generation", "retrieval-augmented generation", "rag pipelines", "rag pipeline", "grounded answers"],
    "ai agents": ["llm agents", "llm-powered agents", "ai agent", "agentic", "agentic ai", "multi-agent", "multi agent", "langgraph", "langchain", "crewai", "autogen"],
    "tool use": ["tool calling", "function calling", "use tools", "tool-use"],
    "structured outputs": ["structured output", "json mode", "json schema"],
    "prompt engineering": ["prompting", "prompt design"],
    "llm evaluation": ["llm evals", "evals", "llm eval", "evaluate and improve llm output", "output quality"],
    "embeddings": ["embedding", "vector embeddings", "sentence transformers", "sentence-transformers"],
    "semantic search": ["vector search", "hybrid search", "hybrid retrieval", "dense retrieval", "bm25", "similarity search"],
    "vector database": ["qdrant", "pgvector", "pinecone", "weaviate", "milvus", "faiss", "chroma", "chromadb"],
    "information retrieval": ["retrieval", "ranking", "re-ranking", "reranking", "rank fusion"],
    "recommender systems": ["recommender", "recommendation", "recommendations", "recommendation system", "recommendation engine"],
    "personalization": ["personalisation", "personalized", "personalised"],
    "websockets": ["websocket", "socket.io"],
    "graph database": ["neo4j", "graph db", "cypher"],
    "cloud deployment": ["cloud deploys", "cloud deploy", "deployed on aws", "deployed on render", "vercel", "heroku"],
    "data structures": ["dsa", "algorithms", "data structures and algorithms"], "oop": ["object oriented", "object-oriented"], "testing": ["unit testing", "pytest", "jest", "junit", "tdd"],
    "agile": ["scrum"], "android": [], "ios": [], "flutter": [], "react native": [], "figma": [], "tableau": ["power bi"], "excel": [],
    "statistics": [], "data analysis": ["analytics", "data analytics"], "etl": ["data pipelines", "data pipeline"], "security": ["cybersecurity", "oauth"],
    "embedded": ["embedded systems", "firmware", "rtos"], "networking": ["tcp/ip", "tcp", "http"], "concurrency": ["multithreading", "multi-threading"],
    "communication": ["communication skills"], "problem solving": ["problem-solving"], "leadership": [], "teamwork": ["collaboration"],
}
_ALIAS: dict[str, str] = {}
for canon, al in SKILLS.items():
    for a in [canon, *al]:
        _ALIAS[a] = canon
_SKILL_RX = re.compile(r"(?<![a-z0-9+#.])(" + "|".join(sorted(map(re.escape, _ALIAS), key=len, reverse=True)) + r")(?![a-z0-9+#])", re.I)
_SINGLE_LETTER = {"c", "r"}  # too ambiguous unless written as e.g. "C/C++", "R programming"

ACTION_VERBS = set("""built developed designed implemented led created optimized improved reduced increased automated launched
deployed architected engineered migrated scaled delivered integrated refactored analyzed researched trained achieved managed
streamlined accelerated owned shipped spearheaded collaborated mentored resolved prototyped contributed reached added
grew won drove cut boosted established created wrote""".split())


def extract_skills(text: str) -> Counter:
    c: Counter = Counter()
    for m in _SKILL_RX.finditer(text or ""):
        raw = m.group(1).lower()
        if raw in _SINGLE_LETTER and not re.search(rf"\b{raw}\s*(/|programming|language|\+\+)", text[m.start(): m.end() + 14], re.I):
            continue
        c[_ALIAS[raw]] += 1
    return c


def _jd_weighted(jd: str) -> dict[str, float]:
    counts = extract_skills(jd)
    req_part = re.split(r"(?i)(nice to have|preferred qualifications|bonus points|good to have)", jd, maxsplit=1)[0]
    req = extract_skills(req_part)
    return {s: (1.5 if req.get(s) else 0.8) + min(n, 4) * 0.25 for s, n in counts.items()}


def resume_text(profile: dict) -> str:
    if profile.get("resume_text"):
        return profile["resume_text"]
    parts = [profile.get("summary", ""), " ".join(profile.get("skills", []))]
    for e in profile.get("experience", []):
        parts += [e.get("title", ""), e.get("company", ""), *e.get("bullets", [])]
    for p in profile.get("projects", []):
        parts += [p.get("name", ""), " ".join(p.get("tech", [])), *p.get("bullets", [])]
    return "\n".join(x for x in parts if x)


def _bullets(profile: dict, text: str) -> list[str]:
    """Resume bullets: from the structured profile when filled, else bullet-marked lines of the resume text."""
    b = [x for e in profile.get("experience", []) for x in e.get("bullets", [])] + [x for p in profile.get("projects", []) for x in p.get("bullets", [])]
    if len(b) >= 3:
        return [x.strip() for x in b if x.strip()]
    marked = re.findall(r"^\s*[•●▪◦\-*–]\s*(.{20,})$", text, re.M)
    return marked or [l.strip() for l in text.splitlines() if len(l.strip()) > 25]


def format_checks(profile: dict, text: str) -> list[dict[str, Any]]:
    words = len(text.split())
    lines = _bullets(profile, text)
    quantified = sum(1 for l in lines if re.search(r"\d", l))
    verbs = sum(1 for l in lines if l.split()[0].lower().strip(",.:") in ACTION_VERBS)
    p = profile.get("personal", {})
    low = text.lower()
    return [
        {"name": "Contact info (email + phone)", "ok": bool((p.get("email") or re.search(r"@\w+\.", text)) and (p.get("phone") or re.search(r"\+?\d[\d\s-]{8,}", text))), "tip": "Put email & phone in the resume header as plain text."},
        {"name": "LinkedIn / GitHub links", "ok": bool(p.get("linkedin") or "linkedin.com" in low) and bool(p.get("github") or "github.com" in low), "tip": "Add LinkedIn and GitHub URLs; many recruiters check them."},
        {"name": "Standard section headings", "ok": all(h in low for h in ("education", "skills")) and ("experience" in low or "projects" in low), "tip": "Use plain headings: Education, Experience, Projects, Skills. Fancy names confuse parsers."},
        {"name": "Length (350-900 words)", "ok": 350 <= words <= 900, "tip": f"Resume is ~{words} words; aim for one dense page (≈400-700 words) as a fresher."},
        {"name": "Quantified impact", "ok": quantified >= max(3, len(lines) // 2), "tip": f"{quantified}/{len(lines)} bullets have numbers. Add metrics (latency -40%, 2k users, 5x faster)."},
        {"name": "Action-verb bullets", "ok": verbs >= max(3, (len(lines) * 2) // 3), "tip": f"{verbs}/{len(lines)} bullets start with a strong verb (Built, Shipped, Designed…)."},
        {"name": "Resume text available", "ok": words > 50, "tip": "Upload your resume PDF (Profile tab) so scoring uses your real resume."},
    ]


def score(profile: dict, job: dict) -> dict[str, Any]:
    jd = f"{job.get('title', '')}\n{job.get('description', '')}"
    weights = _jd_weighted(jd)
    text = resume_text(profile)
    have = extract_skills(text + "\n" + " ".join(profile.get("skills", [])))
    matched = sorted([s for s in weights if s in have], key=lambda s: -weights[s])
    missing = sorted([s for s in weights if s not in have], key=lambda s: -weights[s])
    total = sum(weights.values()) or 1
    kw = round(100 * sum(weights[s] for s in matched) / total) if weights else 50
    checks = format_checks(profile, text)
    fmt = round(100 * sum(c["ok"] for c in checks) / len(checks))
    overall = round(0.75 * kw + 0.25 * fmt)
    return {
        "score": overall, "keyword_score": kw, "format_score": fmt,
        "matched": matched, "missing": missing[:20], "checks": checks,
        "verdict": "Strong match" if overall >= 75 else "Moderate match" if overall >= 55 else "Weak match",
        "projects": rank_projects(profile, weights),
    }


def rank_projects(profile: dict, weights: dict[str, float]) -> list[dict[str, Any]]:
    out = []
    for p in profile.get("projects", []):
        if not p.get("name"):
            continue
        ptxt = " ".join([p.get("name", ""), " ".join(p.get("tech", [])), *p.get("bullets", []), p.get("description", "")])
        skills = extract_skills(ptxt)
        hit = [s for s in skills if s in weights]
        rel = sum(weights[s] for s in hit)
        out.append({"name": p["name"], "relevance": min(100, round(100 * rel / max(1.0, sum(sorted(weights.values(), reverse=True)[:4])))), "matched": hit})
    return sorted(out, key=lambda x: -x["relevance"])
