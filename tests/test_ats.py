from jobpilot import ats

JD = """Build LLM-powered agents that use tools. Run semantic search over a jobs index with embeddings.
Requirements: Python, SQL, Docker. Nice to have: recommender systems, LLM evals."""


def test_extract_skills_aliases():
    s = ats.extract_skills("Built LangGraph agents, hybrid retrieval with BM25 in Qdrant, k8s and Postgres")
    assert {"ai agents", "semantic search", "vector database", "kubernetes", "sql"} <= set(s)


def test_generic_words_are_not_skills():
    # "sales agents" isn't AI agents; a lone "C" in prose isn't the C language
    assert set(ats.extract_skills("Our sales agents talk to customers. Plan C is fine.")) == set()


def test_score_reports_real_gaps(profile):
    sc = ats.score(profile, {"title": "AI Engineer", "description": JD})
    assert {"python", "sql", "docker", "semantic search", "embeddings"} <= set(sc["matched"])
    assert {"recommender systems", "llm evaluation", "tool use"} <= set(sc["missing"])
    assert 0 < sc["score"] < 100


def test_projects_ranked_by_relevance(profile):
    sc = ats.score(profile, {"title": "Search Engineer", "description": JD})
    assert sc["projects"][0]["name"] == "Search Engine"
    assert sc["projects"][0]["relevance"] > sc["projects"][-1]["relevance"]


def test_format_checks_use_bullets(profile):
    names = {c["name"]: c["ok"] for c in ats.format_checks(profile, ats.resume_text(profile))}
    assert names["Contact info (email + phone)"] and names["LinkedIn / GitHub links"]
