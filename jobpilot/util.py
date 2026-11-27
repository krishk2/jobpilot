from __future__ import annotations

import hashlib
import html
import re
from datetime import date, datetime, timedelta, timezone

from bs4 import BeautifulSoup

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def job_id(*parts: str) -> str:
    return hashlib.sha1("|".join(p.strip().lower() for p in parts if p).encode()).hexdigest()[:16]


def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    if "<" not in s:
        return html.unescape(s).strip()
    soup = BeautifulSoup(s, "html.parser")
    for br in soup.find_all(["br"]):
        br.replace_with("\n")
    for li in soup.find_all("li"):
        li.insert_before("\n• ")
    for blk in soup.find_all(["p", "div", "h1", "h2", "h3", "h4", "ul", "ol", "tr"]):
        blk.insert_after("\n")
    text = soup.get_text()
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def to_date_str(v) -> str | None:
    """Best-effort normalize many date formats (epoch ms, ISO, 'Posted 3 Days Ago') to YYYY-MM-DD."""
    if v is None or v == "":
        return None
    today = date.today()
    if isinstance(v, (int, float)):
        ts = v / 1000 if v > 1e11 else v
        return datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()
    if isinstance(v, (datetime, date)):
        return (v.date() if isinstance(v, datetime) else v).isoformat()
    s = str(v).strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    low = s.lower()
    if "today" in low or "just" in low:
        return today.isoformat()
    if "yesterday" in low:
        return (today - timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+?\s*(day|hour|week|month)", low)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        delta = {"day": timedelta(days=n), "hour": timedelta(hours=n), "week": timedelta(weeks=n), "month": timedelta(days=30 * n)}[unit]
        return (today - delta).isoformat() if unit != "hour" else today.isoformat()
    return parse_human_date(s)


_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_human_date(s: str) -> str | None:
    s = s.strip().rstrip(".,")
    for fmt in ("%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y", "%d %m %Y", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(re.sub(r"(\d)(st|nd|rd|th)", r"\1", s.replace(",", "")), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def norm_company(name: str) -> str:
    s = (name or "").lower()
    s = re.sub(r"\b(inc|llc|ltd|limited|pvt|private|corp|corporation|co|technologies|technology|labs|software|solutions|india|group)\b\.?", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)
