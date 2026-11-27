from datetime import date

import pytest

from jobpilot.eligibility import check, extract_requirements

Y = date.today().year


@pytest.mark.parametrize("text, years", [
    (f'"This role is intended for {Y} and {Y - 1} graduates only." Founded in 1994.', [Y - 1, Y]),
    (f"Eligible batch: {Y - 2}/{Y - 1}/{Y} B.Tech graduates.", [Y - 2, Y - 1, Y]),
    (f"Hiring {Y - 1} passouts and {Y} pass-outs.", [Y - 1, Y]),
    (f"Open to students in the Class of {Y + 1}.", [Y + 1]),
    (f"Must graduate between December {Y - 1} and June {Y}.", [Y - 1, Y]),
    (f"Graduation year: {Y - 3} - {Y - 1}", [Y - 3, Y - 2, Y - 1]),
    (f"YOP: {Y - 1}, {Y} only", [Y - 1, Y]),
    (f"B.Tech - CS. {Y - 1} and {Y + 1} graduates welcome.", [Y - 1, Y + 1]),  # "-" earlier in line is not a range
    ("Since 2010 we have hired thousands of graduates.", []),                   # company history is not a batch
])
def test_graduation_years(text, years):
    assert extract_requirements(text)["grad_years"] == years


@pytest.mark.parametrize("text, mn, mx", [
    ("3+ years of experience in Java", 3, None),
    ("Experience: 4-6 Yrs. Location: Pune", 4, 6),
    ("Requires 3 years’ experience in Java.", 3, None),
    ("Minimum Experience: 2 Years in backend.", 2, None),
    ("Bachelor degree and 2 years of professional software development experience.", 2, None),
    ("Freshers welcome! 0-1 years of experience.", 0, 1),  # upper bound of a range isn't a separate minimum
    ("3+ years Python and 5+ years of overall experience", 5, None),  # strictest wins
])
def test_experience(text, mn, mx):
    r = extract_requirements(text)
    assert r["min_years"] == mn and r["max_years"] == mx


def test_batch_targeted_role_counts_as_fresher():
    r = extract_requirements(f"This role is intended for {Y} graduates only.")
    assert r["fresher_friendly"] and r["min_years"] == 0


def _job(title, desc="", location="Bengaluru", **kw):
    return {"title": title, "description": desc, "location": location, **kw}


def test_batch_match_and_mismatch(profile):
    gy = profile["graduation_year"]
    assert check(profile, _job("Software Engineer", f"For {gy} graduates only."))["status"] == "eligible"
    r = check(profile, _job("Software Engineer", f"For {gy - 2} graduates only."))
    assert r["status"] == "ineligible" and any("Eligible batches" in x for x in r["reasons"])


@pytest.mark.parametrize("title", ["Software Dev Engineer II", "SDE-2 Backend", "Engineer 2, Software Development", "Software Engineer III"])
def test_level_titles_are_not_entry(profile, title):
    assert check(profile, _job(title))["status"] == "ineligible"


def test_level_one_title_is_fine(profile):
    assert check(profile, _job("Software Engineer I", "0-1 years of experience"))["status"] == "eligible"


def test_experience_requirement(profile):
    r = check(profile, _job("Backend Engineer", "Minimum 3 years of experience in Java"))
    assert r["status"] == "ineligible" and "Needs 3+ yrs" in r["reasons"][0]


def test_students_only_after_graduation(profile):
    profile["graduation_year"] = Y - 1
    r = check(profile, _job("Software Engineering Intern", "Currently pursuing a B.Tech degree."))
    assert r["status"] == "ineligible" and any("currently enrolled" in x for x in r["reasons"])


def test_internship_for_current_student(profile):
    r = check(profile, _job("Software Engineer Intern", "6-month internship building LLM agents."))
    assert r["status"] == "eligible" and "current student" in r["reasons"][0]


@pytest.mark.parametrize("location, remote, status", [
    ("Bengaluru, Karnataka", 0, "eligible"),
    ("Hyderabad", 0, "eligible"),
    ("San Francisco, CA", 0, "ineligible"),
    ("New York, NY (HQ)", 1, "ineligible"),   # "remote" but anchored to a US city
    ("Remote", 1, "eligible"),
])
def test_locations(profile, location, remote, status):
    assert check(profile, _job("Software Engineer", "0-1 years of experience", location, remote=remote))["status"] == status


def test_seniority_keywords(profile):
    assert check(profile, _job("Senior Software Engineer"))["status"] == "ineligible"


def test_phd_title(profile):
    assert check(profile, _job("PhD Internship", "PhD students in ML"))["status"] == "ineligible"


def test_ai_analysis_overrides_regex(profile):
    job = _job("Software Engineer", "We need great people.", analysis={
        "min_years_experience": 0, "max_years_experience": None, "eligible_graduation_years": [profile["graduation_year"]],
        "degree_levels": ["bachelors"], "students_only": False})
    assert check(profile, job)["status"] == "eligible"
