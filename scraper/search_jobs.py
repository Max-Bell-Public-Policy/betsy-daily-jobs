"""
Daily job scraper for Betselot Bekele's job search criteria.

Criteria:
- Canada only, NO Quebec, NO federal government jobs
- NO bilingual (English/French) required roles
- Target: provincial governments, crown corps, provincial regulators, SROs, associations
- Profile: Economics/Public Policy, capital markets regulation, ~3 years ECMA experience
"""

import json
import re
import time
import random
from datetime import date, datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from duckduckgo_search import DDGS

# ── Search criteria ──────────────────────────────────────────────────────────

INCLUDE_KEYWORDS = [
    "policy analyst", "regulatory analyst", "compliance analyst",
    "research analyst", "policy advisor", "policy officer",
    "regulatory affairs", "capital markets", "securities analyst",
    "financial analyst", "economic analyst", "research officer",
    "program analyst", "policy and research"
]

INCLUDE_PROVINCES = [
    "ontario", "alberta", "british columbia", "bc", "saskatchewan",
    "manitoba", "nova scotia", "new brunswick", "pei", "newfoundland"
]

EXCLUDE_PATTERNS = [
    r"bilingual", r"bilingue", r"french required", r"fran[çc]ais",
    r"government of canada", r"gouvernement du canada",
    r"federal public service", r"public service commission",
    r"canada\.ca", r"gc\.ca", r"quebec", r"qu[ée]bec",
    r"treasury board", r"department of (finance|justice|health) canada"
]

TARGET_ORGS = [
    "Ontario Securities Commission", "OSC",
    "Financial Services Regulatory Authority", "FSRA",
    "Alberta Securities Commission", "ASC",
    "BC Securities Commission", "BCSC",
    "CIRO", "Canadian Investment Regulatory Organization",
    "Government of Alberta", "Government of Ontario", "Government of BC",
    "BC Public Service", "Alberta Public Service", "Ontario Public Service",
    "Export Development Canada", "EDC",
    "Business Development Bank", "BDC",
    "AIMCo", "OMERS", "Ontario Teachers"
]

DDG_QUERIES = [
    '"policy analyst" Alberta OR Ontario OR "British Columbia" 2026 open apply',
    '"regulatory analyst" OR "compliance analyst" provincial Canada 2026 -federal -bilingual',
    '"policy advisor" Alberta OR Ontario crown corporation regulator 2026',
    'FSRA OR ASC OR BCSC OR CIRO analyst jobs open 2026',
    '"research analyst" OR "program analyst" economics finance provincial Canada 2026',
    'site:jobpostings.alberta.ca "policy analyst" OR "research analyst" 2026',
    'site:gojobs.gov.on.ca "policy analyst" OR "analyst" economics 2026',
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

# ── Helpers ──────────────────────────────────────────────────────────────────

def is_excluded(text: str) -> bool:
    text_lower = text.lower()
    return any(re.search(p, text_lower) for p in EXCLUDE_PATTERNS)


def score_job(title: str, body: str, org: str = "") -> int:
    """Score a job for relevance to Betselot's profile. Higher = better."""
    score = 0
    combined = f"{title} {body} {org}".lower()

    for kw in INCLUDE_KEYWORDS:
        if kw in combined:
            score += 10 if kw in title.lower() else 3

    for prov in INCLUDE_PROVINCES:
        if prov in combined:
            score += 5

    for org_name in TARGET_ORGS:
        if org_name.lower() in combined:
            score += 8

    # Bonus for seniority match (junior/intermediate preferred)
    if any(w in title.lower() for w in ["junior", "intermediate", "analyst i", "officer"]):
        score += 5
    if "senior" in title.lower() or "director" in title.lower() or "manager" in title.lower():
        score -= 5

    return score


def extract_deadline(text: str) -> str:
    patterns = [
        r"clos(?:ing|ed?)\s*(?:date)?[:\s]*([A-Za-z]+\s+\d{1,2},?\s*\d{4})",
        r"apply\s+by[:\s]*([A-Za-z]+\s+\d{1,2},?\s*\d{4})",
        r"deadline[:\s]*([A-Za-z]+\s+\d{1,2},?\s*\d{4})",
        r"(\w+ \d{1,2},? 202[5-9])",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return "Not specified"


def extract_salary(text: str) -> str:
    m = re.search(
        r"\$[\d,]+(?:\.\d{2})?\s*[-–to]+\s*\$[\d,]+(?:,\d{3})?(?:/yr|/year|annually)?",
        text, re.IGNORECASE
    )
    return m.group(0) if m else "Not disclosed"


def clean_title(title: str) -> str:
    return re.sub(r"\s*[|\-–]\s*(jobs?|careers?|employment|hiring).*", "", title, flags=re.IGNORECASE).strip()


# ── Scrapers ─────────────────────────────────────────────────────────────────

def search_ddg(max_results: int = 30) -> list[dict]:
    """Search DuckDuckGo for jobs matching criteria."""
    results = []
    ddgs = DDGS()

    for query in DDG_QUERIES:
        try:
            hits = list(ddgs.text(query, max_results=6, region="ca-en"))
            for h in hits:
                title = clean_title(h.get("title", ""))
                body = h.get("body", "")
                url = h.get("href", "")

                if not title or is_excluded(f"{title} {body} {url}"):
                    continue

                score = score_job(title, body)
                if score < 5:
                    continue

                results.append({
                    "title": title,
                    "organization": extract_org(title, body, url),
                    "location": extract_location(body),
                    "url": url,
                    "deadline": extract_deadline(body),
                    "salary": extract_salary(body),
                    "snippet": body[:250] + "..." if len(body) > 250 else body,
                    "score": score,
                    "source": "DuckDuckGo"
                })
            time.sleep(random.uniform(1.5, 3.0))
        except Exception as e:
            print(f"DDG query failed: {e}")

    return results


def scrape_alberta_jobs() -> list[dict]:
    """Scrape Alberta government job board directly."""
    results = []
    search_terms = ["policy analyst", "research analyst", "regulatory analyst", "policy advisor"]

    for term in search_terms:
        try:
            url = f"https://jobpostings.alberta.ca/jobs/search?q={term.replace(' ', '+')}&l=Alberta"
            r = requests.get(url, headers=HEADERS, timeout=15)
            if r.status_code != 200:
                continue

            soup = BeautifulSoup(r.text, "html.parser")
            job_cards = soup.select(".job-result, .result, [class*='job-card'], [class*='job_result']")

            for card in job_cards[:8]:
                title_el = card.select_one("h2, h3, .title, [class*='title']")
                link_el = card.select_one("a[href]")
                snippet = card.get_text(" ", strip=True)

                if not title_el:
                    continue

                title = clean_title(title_el.get_text(strip=True))
                if is_excluded(f"{title} {snippet}"):
                    continue

                href = link_el["href"] if link_el else ""
                if href and not href.startswith("http"):
                    href = "https://jobpostings.alberta.ca" + href

                score = score_job(title, snippet)
                if score < 5:
                    continue

                results.append({
                    "title": title,
                    "organization": "Government of Alberta",
                    "location": "Edmonton, AB",
                    "url": href or "https://jobpostings.alberta.ca",
                    "deadline": extract_deadline(snippet),
                    "salary": extract_salary(snippet),
                    "snippet": snippet[:250] + "..." if len(snippet) > 250 else snippet,
                    "score": score + 5,  # Bonus: confirmed provincial
                    "source": "Alberta Job Board"
                })

            time.sleep(random.uniform(1.0, 2.0))
        except Exception as e:
            print(f"Alberta scrape failed for '{term}': {e}")

    return results


def scrape_eluta_org(org_slug: str, org_name: str, location: str) -> list[dict]:
    """Scrape Eluta.ca for a specific organization's job listings."""
    results = []
    try:
        url = f"https://www.eluta.ca/jobs-at-{org_slug}"
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return results

        soup = BeautifulSoup(r.text, "html.parser")
        rows = soup.select("table tr, .job-listing, li.job")

        for row in rows[:10]:
            text = row.get_text(" ", strip=True)
            links = row.select("a[href]")
            if not text or len(text) < 10:
                continue

            title_el = row.select_one("a, strong, b")
            title = clean_title(title_el.get_text(strip=True)) if title_el else text[:80]

            if is_excluded(f"{title} {text}"):
                continue
            if not any(kw in f"{title} {text}".lower() for kw in ["analyst", "advisor", "policy", "regulatory", "compliance", "officer"]):
                continue

            href = links[0]["href"] if links else ""
            if href and not href.startswith("http"):
                href = "https://www.eluta.ca" + href

            score = score_job(title, text, org_name)
            results.append({
                "title": title,
                "organization": org_name,
                "location": location,
                "url": href or url,
                "deadline": extract_deadline(text),
                "salary": extract_salary(text),
                "snippet": text[:250] + "..." if len(text) > 250 else text,
                "score": score + 8,  # Bonus: confirmed org
                "source": f"Eluta – {org_name}"
            })

    except Exception as e:
        print(f"Eluta scrape failed for {org_name}: {e}")

    return results


def extract_org(title: str, body: str, url: str) -> str:
    combined = f"{title} {body} {url}".lower()
    org_map = {
        "ontario securities commission": "Ontario Securities Commission",
        "osc": "Ontario Securities Commission",
        "financial services regulatory": "FSRA Ontario",
        "fsra": "FSRA Ontario",
        "alberta securities commission": "Alberta Securities Commission",
        "asc": "Alberta Securities Commission",
        "bc securities commission": "BC Securities Commission",
        "bcsc": "BC Securities Commission",
        "ciro": "CIRO",
        "government of alberta": "Government of Alberta",
        "alberta.ca": "Government of Alberta",
        "government of ontario": "Government of Ontario",
        "ontario.ca": "Government of Ontario",
        "bc public service": "BC Public Service",
        "gov.bc.ca": "BC Public Service",
        "export development canada": "Export Development Canada",
        "business development bank": "BDC",
        "omers": "OMERS",
        "para": "PARA – Physicians of Alberta",
    }
    for key, val in org_map.items():
        if key in combined:
            return val
    # Try to extract from URL domain
    m = re.search(r"https?://(?:www\.)?([^/]+)", url)
    if m:
        domain = m.group(1).replace("-", " ").replace(".", " ").title()
        return domain[:40]
    return "See posting"


def extract_location(body: str) -> str:
    body_lower = body.lower()
    locations = [
        ("toronto", "Toronto, ON"), ("edmonton", "Edmonton, AB"),
        ("calgary", "Calgary, AB"), ("vancouver", "Vancouver, BC"),
        ("victoria", "Victoria, BC"), ("winnipeg", "Winnipeg, MB"),
        ("regina", "Regina, SK"), ("ottawa", "Ottawa, ON"),
        ("ontario", "Ontario"), ("alberta", "Alberta"),
        ("british columbia", "British Columbia"),
    ]
    for key, label in locations:
        if key in body_lower:
            return label
    return "Canada"


# ── Dedup & rank ─────────────────────────────────────────────────────────────

def dedup(jobs: list[dict]) -> list[dict]:
    seen = set()
    unique = []
    for j in jobs:
        key = re.sub(r"\W+", "", j["title"].lower()[:40])
        if key not in seen:
            seen.add(key)
            unique.append(j)
    return unique


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print(f"Starting job search — {date.today()}")
    all_jobs = []

    # 1. DuckDuckGo broad search
    print("Searching DuckDuckGo...")
    all_jobs.extend(search_ddg())

    # 2. Alberta government board
    print("Scraping Alberta job board...")
    all_jobs.extend(scrape_alberta_jobs())

    # 3. Eluta for key orgs
    eluta_targets = [
        ("osc", "Ontario Securities Commission", "Toronto, ON"),
        ("alberta-securities-commission", "Alberta Securities Commission", "Calgary, AB"),
        ("financial-services-regulatory-authority-of-ontario", "FSRA Ontario", "Toronto, ON"),
        ("ciro-ocri", "CIRO", "Toronto / Calgary / Vancouver"),
    ]
    for slug, name, loc in eluta_targets:
        print(f"Scraping Eluta for {name}...")
        all_jobs.extend(scrape_eluta_org(slug, name, loc))
        time.sleep(1.0)

    # Dedup, sort, pick top 5
    all_jobs = dedup(all_jobs)
    all_jobs.sort(key=lambda j: j["score"], reverse=True)
    top5 = all_jobs[:5]

    # Strip score from output
    for j in top5:
        j.pop("score", None)

    output = {
        "updated": datetime.utcnow().strftime("%B %d, %Y at %H:%M UTC"),
        "updated_iso": datetime.utcnow().isoformat(),
        "jobs": top5
    }

    out_path = Path(__file__).parent.parent / "jobs.json"
    out_path.write_text(json.dumps(output, indent=2, ensure_ascii=False))
    print(f"Saved {len(top5)} jobs to {out_path}")


if __name__ == "__main__":
    main()
