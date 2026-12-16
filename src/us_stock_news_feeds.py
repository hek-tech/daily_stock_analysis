"""Independent, bounded headline feeds for the US Telegram watchlist."""
from dataclasses import dataclass
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
import json
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

# Only fixed, reviewed issuers/aliases are sent to these endpoints.
ISSUERS = {
    "NVDA": (("NVIDIA", "Jensen Huang"), ("Congress", "testimony", "export controls", "earnings")),
    "GOOGL": (("Alphabet", "Google"), ("antitrust", "court", "cloud", "earnings")),
    "CEG": (("Constellation Energy",), ("NRC", "power contract", "nuclear", "earnings")),
    "STRL": (("Sterling Infrastructure",), ("contract", "backlog", "acquisition", "earnings")),
    "UBER": (("Uber", "Uber Technologies"), ("regulation", "robotaxi", "court", "earnings")),
}
SEC_CIKS = {"NVDA": 1045810, "GOOGL": 1652044, "CEG": 1868275,
            "STRL": 874238, "UBER": 1543151}
MAX_BYTES = 750_000


@dataclass(frozen=True)
class Headline:
    title: str
    url: str
    source: str
    published: str


def _domains_and_urls(code):
    aliases, themes = ISSUERS[code]
    query = "(" + " OR ".join(f'"{a}"' for a in aliases) + ")"
    terms = "(" + " OR ".join(f'"{term}"' for term in themes) + ")"
    g = "https://news.google.com/rss/search?"
    query_params = {"hl": "en-US", "gl": "US", "ceid": "US:en"}
    return (
        ("Google News (catalysts)", g + urlencode({**query_params, "q": f"{query} {terms} when:7d"})),
        ("Yahoo Finance", "https://feeds.finance.yahoo.com/rss/2.0/headline?" +
         urlencode({"s": code, "region": "US", "lang": "en-US"})),
    )


def _fetch(url, *, user_agent="Mozilla/5.0 (compatible; StockNewsDigest/1.0)"):
    req = Request(url, headers={"User-Agent": user_agent,
                                "Accept": "application/rss+xml, application/xml, text/xml"})
    with urlopen(req, timeout=5) as response:
        return response.read(MAX_BYTES + 1)


def _parse(data, code, provider, today, days):
    if len(data) > MAX_BYTES or re.search(br"<!\s*(DOCTYPE|ENTITY)", data, re.I):
        raise ValueError("Invalid RSS payload")
    root = ET.fromstring(data)
    if root.tag != "rss" or root.find("channel") is None:
        raise ValueError("Unexpected RSS document")
    aliases, _ = ISSUERS[code]
    pattern = r"(?<!\w)(?:" + "|".join(map(re.escape, (*aliases, code))) + r")(?!\w)"
    records = []
    for item in root.findall("./channel/item")[:35]:
        title = " ".join((item.findtext("title") or "").split())[:320]
        link = (item.findtext("link") or "").strip()
        if not title or not re.search(pattern, title, re.I):
            continue
        parsed = urlsplit(link)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or len(link) > 2500:
            continue
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "").date()
        except (TypeError, ValueError, OverflowError):
            continue
        if not today - timedelta(days=days) <= published <= today + timedelta(days=1):
            continue
        source = " ".join((item.findtext("source") or provider).split())[:90]
        records.append(Headline(title, link, source, published.isoformat()))
    return records


def fetch_sec_filings(code, *, days, user_agent, today=None, fetch=None):
    """Optional official source; SEC requires an identified client/contact."""
    if code not in SEC_CIKS or not re.search(r"[^ @]+@[^ @]+\.[^ @]+", user_agent or ""):
        return None
    today = today or date.today()
    cik = SEC_CIKS[code]
    url = f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
    try:
        raw = (fetch or _fetch)(url, user_agent=user_agent)
        if len(raw) > MAX_BYTES:
            raise ValueError("SEC submissions payload too large")
        recent = json.loads(raw)["filings"]["recent"]
        rows = []
        for form, filed, accession in zip(
            recent["form"][:60], recent["filingDate"][:60], recent["accessionNumber"][:60]
        ):
            if form not in {"8-K", "8-K/A", "10-Q", "10-K", "10-Q/A", "10-K/A"}:
                continue
            if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
                continue
            if not today - timedelta(days=days) <= date.fromisoformat(filed) <= today + timedelta(days=1):
                continue
            link = (f"https://www.sec.gov/Archives/edgar/data/{cik}/"
                    f"{accession.replace('-', '')}/{accession}-index.htm")
            rows.append(Headline(f"{code} filed Form {form}", link, "SEC EDGAR", filed))
        return ("SEC EDGAR", True, rows[:3])
    except (OSError, ValueError, TypeError, KeyError):
        return ("SEC EDGAR", False, [])


def fetch_us_stock_headlines(code, *, days, today=None, fetch=None):
    """Return ordered provider outcomes; an empty successful feed is not an error."""
    if code not in ISSUERS:
        return []
    today = today or date.today()
    fetch = fetch or _fetch
    outcomes = []
    seen = set()
    for provider, url in _domains_and_urls(code):
        try:
            results = _parse(fetch(url), code, provider, today, days)
        except (OSError, ValueError, ET.ParseError):
            outcomes.append((provider, False, []))
            continue
        unique = []
        for hit in sorted(results, key=lambda h: h.published, reverse=True):
            # RSS aggregators can append a publisher label to identical titles.
            key = re.sub(r"\W+", "", hit.title.split(" - ")[0]).lower()
            if key not in seen:
                seen.add(key)
                unique.append(hit)
        outcomes.append((provider, True, unique[:3]))
    return outcomes
