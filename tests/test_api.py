"""HTTP API: local-only protections, manual jobs, description capture, settings masking."""
import pytest
from fastapi.testclient import TestClient

from jobpilot.main import app

LOCAL = "http://127.0.0.1"


@pytest.fixture
def client(saved_profile, settings):
    return TestClient(app, base_url=LOCAL, headers={"X-JobPilot": "1"})


def test_rejects_foreign_host_and_missing_header(saved_profile):
    assert TestClient(app, base_url="http://evil.example").get("/api/profile").status_code == 403
    assert TestClient(app, base_url=LOCAL).post("/api/refresh").status_code == 403  # no X-JobPilot header


def test_manual_job_is_scored(client, saved_profile):
    gy = saved_profile["graduation_year"]
    j = client.post("/api/jobs/manual", json={"title": "SDE 1", "company": "Acme", "location": "Pune",
                                              "description": f"Hiring {gy} batch. 0-1 years. Python, SQL. Last date to apply: 20th December 2030."}).json()
    assert j["eligibility_status"] == "eligible"
    assert (j["deadline"], j["deadline_source"]) == ("2030-12-20", "extracted")
    assert j["ats_score"] > 0


def test_capture_fills_missing_description(client):
    url = "https://www.linkedin.com/jobs/view/999000111/"
    first = client.post("/api/jobs/manual", json={"url": url, "title": "SDE", "company": "Acme",
                                                  "page_html": "<html><body></body></html>"}).json()
    assert not first["description"].strip()
    page = ('<script type="application/ld+json">{"@type":"JobPosting","title":"SDE","hiringOrganization":{"name":"Acme"},'
            '"validThrough":"2030-01-31","description":"0-1 years of experience. Python."}</script>')
    second = client.post("/api/jobs/manual", json={"url": url + "?trk=x", "page_html": page}).json()
    assert second["updated"] and "Python" in second["description"]
    assert (second["deadline"], second["deadline_source"]) == ("2030-01-31", "source")
    assert client.post("/api/jobs/match-url", json={"url": url}).json()["has_description"]


def test_status_and_applied_date(client):
    j = client.post("/api/jobs/manual", json={"title": "Backend Dev", "company": "Beta", "description": "0-1 years."}).json()
    r = client.patch(f"/api/jobs/{j['id']}", json={"status": "applied"}).json()
    assert r["status"] == "applied" and r["applied_at"]
    assert client.patch(f"/api/jobs/{j['id']}", json={"status": "bogus"}).status_code == 400


def test_secrets_are_masked(client):
    client.put("/api/settings", json={"anthropic_api_key": "sk-ant-secret-1234567890", "groq_api_key": "gsk_secretsecret9999",
                                      "email_app_password": "abcd abcd abcd abcd"})
    s = client.get("/api/settings").json()
    assert "secret" not in s["anthropic_api_key"] and "secret" not in s["groq_api_key"] and "abcd" not in s["email_app_password"]
    client.put("/api/settings", json={"groq_api_key": s["groq_api_key"]})  # masked value sent back must not overwrite
    from jobpilot import config
    assert config.load("settings")["groq_api_key"] == "gsk_secretsecret9999"


def test_autofill_profile(client, saved_profile):
    f = client.get("/api/autofill/profile").json()["fields"]
    assert f["full_name"] == "Test Candidate" and f["phone_national"] == "9000000000"
