"""Deadline extraction, JSON-LD job import, job-alert email parsing, link classification."""
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pytest

from jobpilot.sources import email_alerts, links
from jobpilot.sources.url_import import extract_deadline, parse_html
from jobpilot.util import to_date_str


@pytest.mark.parametrize("text, expected", [
    ("Last date to apply: 15th December 2026", "2026-12-15"),
    ("Apply by Dec 20, 2026.", "2026-12-20"),
    ("Applications close on 2026-12-31", "2026-12-31"),
    ("deadline - 05/01/2027", "2027-01-05"),
    ("No deadline mentioned here.", None),
])
def test_deadlines(text, expected):
    assert extract_deadline(text) == expected


def test_relative_dates():
    assert to_date_str("Posted Today") is not None
    assert to_date_str(1700000000000) == "2023-11-14"


def test_jsonld_jobposting():
    html = """<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"JobPosting","title":"SDE I",
      "hiringOrganization":{"@type":"Organization","name":"Acme"},"datePosted":"2026-11-25","validThrough":"2026-12-10T00:00",
      "description":"<p>0-1 years. Python.</p>","jobLocation":{"address":{"addressLocality":"Pune","addressCountry":"IN"}},
      "baseSalary":{"currency":"INR","value":{"minValue":800000,"maxValue":1200000,"unitText":"YEAR"}}}]}</script>"""
    d = parse_html("https://acme.com/jobs/1", html)
    assert (d["title"], d["company"], d["deadline"], d["posted_at"]) == ("SDE I", "Acme", "2026-12-10", "2026-11-25")
    assert "Pune" in d["location"] and "800000" in d["salary"]


def _mail(html):
    m = MIMEMultipart("alternative")
    m["Subject"], m["From"], m["Message-ID"] = "Jobs for you", "alerts@example.com", "<x@y>"
    m.attach(MIMEText("plain", "plain"))
    m.attach(MIMEText(html, "html"))
    return m


def test_linkedin_alert_email():
    html = """<table><tr><td><a href="https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc"><img src="l.png"></a></td>
      <td><a href="https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc">Software Engineer I</a><p>Acme Corp · Bengaluru, India</p></td></tr>
      <tr><td><a href="https://www.linkedin.com/comm/jobs/search/?keywords=sde">See all jobs</a></td></tr></table>"""
    jobs = email_alerts.parse_message(_mail(html))
    assert len(jobs) == 1  # logo + title links merged, search link ignored
    j = jobs[0]
    assert (j["url"], j["title"], j["company"], j["location"]) == (
        "https://www.linkedin.com/jobs/view/4012345678/", "Software Engineer I", "Acme Corp", "Bengaluru, India")


def test_redirect_wrapped_links():
    html = '<a href="https://www.google.com/url?q=https%3A%2F%2Fwww.naukri.com%2Fjob-listings-sde-xyz-bengaluru-0-to-2-years-271124012345%3Fsrc%3Dalert">SDE</a>'
    jobs = email_alerts.parse_message(_mail(html))
    assert jobs[0]["source"] == "naukri" and jobs[0]["url"].endswith("271124012345")


@pytest.mark.parametrize("url, kind, platform, value", [
    ("https://boards.greenhouse.io/stripe", "board", "greenhouse", "stripe"),
    ("https://job-boards.greenhouse.io/stripe/jobs/8172510", "job", None, None),
    ("https://boards.greenhouse.io/embed/job_board?for=airbnb", "board", "greenhouse", "airbnb"),
    ("https://jobs.lever.co/palantir", "board", "lever", "palantir"),
    ("https://jobs.lever.co/palantir/0a1b2c3d-1111-2222-3333-444455556666", "job", None, None),
    ("https://jobs.ashbyhq.com/ramp", "board", "ashby", "ramp"),
    ("https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite", "board", "workday", "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite"),
    ("https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/India/SWE_JR1", "job", None, None),
    ("https://acme.keka.com/careers/", "board", "keka", "acme"),
    ("https://www.linkedin.com/jobs/view/123/", "job", None, None),
    ("https://careers.example.com/open-roles", "page", None, None),
])
def test_link_classification(url, kind, platform, value):
    c = links.classify(url)
    assert c["kind"] == kind and c.get("platform") == platform and c.get("value") == value


def test_embedded_boards():
    html = ('<script src="https://boards.greenhouse.io/embed/job_board/js?for=acmeco"></script>'
            '<iframe src="https://acme3.wd1.myworkdayjobs.com/en-US/External"></iframe>')
    assert links.find_embedded_boards(html) == [("greenhouse", "acmeco"), ("workday", "https://acme3.wd1.myworkdayjobs.com/External")]
