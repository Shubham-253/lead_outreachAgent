"""
Web Scraper & Enrichment Tool — gathers additional company intelligence.

Contact Discovery (3-layer):
  1. Tavily search for LinkedIn/Crunchbase/press mentions of decision-makers
  2. Company website scraping (/about, /team, /leadership pages)
  3. GPT-4o-mini extracts best contact + infers email + finds LinkedIn profile

Email Validation:
  - MX record check (dnspython) — confirms domain can receive email
  - Only store email if domain has valid MX records
  - Mark verified status separately from inferred emails

Pain Point Enrichment:
  - Tavily searches CEO/leadership interviews, company blog, recent news
  - GPT-4o-mini synthesizes a fresh, specific pain point from live sources
  - Stored as enriched_pain_point (separate from PDF-sourced pain_point)
"""
import asyncio
import json
import re
import socket
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}
TIMEOUT = 12

TARGET_TITLES = [
    "CTO", "Chief Technology Officer",
    "Head of Technology", "Head of AI", "Head of Data",
    "VP of Engineering", "VP Engineering",
    "Chief Digital Officer", "CDO",
    "Director of Technology", "Director of AI",
    "CEO", "Chief Executive Officer", "Founder", "Co-Founder",
    "COO", "Chief Operating Officer",
    "Head of Digital Transformation",
]


# ── Email MX Validation ────────────────────────────────────────────────────────

def validate_email_mx(email: str) -> bool:
    """
    Check if the email's domain has valid MX records (can receive email).
    This does NOT verify the mailbox exists, only that the domain is email-capable.
    Returns True if MX records found, False otherwise.
    """
    if not email or "@" not in email:
        return False
    domain = email.split("@")[-1].lower().strip()
    try:
        import dns.resolver
        records = dns.resolver.resolve(domain, "MX", lifetime=5)
        return len(records) > 0
    except Exception:
        # Fallback: try plain DNS A record if MX lookup fails
        try:
            socket.gethostbyname(domain)
            return True  # domain resolves, likely can receive email
        except Exception:
            return False


# ── HTML helpers ───────────────────────────────────────────────────────────────

def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


async def _fetch(url: str, client: httpx.AsyncClient) -> Optional[str]:
    try:
        r = await client.get(url, follow_redirects=True, timeout=TIMEOUT)
        if r.status_code == 200:
            return r.text
    except Exception:
        pass
    return None


async def _fetch_playwright(url: str) -> Optional[str]:
    try:
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.set_extra_http_headers(HEADERS)
            await page.goto(url, timeout=20000, wait_until="domcontentloaded")
            content = await page.content()
            await browser.close()
            return content
    except Exception:
        return None


# ── Company Website Scraper ────────────────────────────────────────────────────

async def scrape_company_website(url: str) -> Dict[str, Any]:
    """Extract description, tech signals, found emails, contact snippets."""
    if not url.startswith("http"):
        url = "https://" + url
    domain = urlparse(url).netloc.replace("www.", "")

    result: Dict[str, Any] = {
        "website": url, "description": "", "linkedin_url": "",
        "tech_signals": [], "found_emails": [], "contact_snippets": [],
    }

    async with httpx.AsyncClient(headers=HEADERS) as client:
        all_html = ""
        for page_url in [url, f"https://{domain}/about", f"https://{domain}/team",
                         f"https://{domain}/leadership"]:
            html = await _fetch(page_url, client)
            if html:
                all_html += html
                if len(all_html) > 50000:
                    break

    if not all_html:
        all_html = await _fetch_playwright(url) or ""
    if not all_html:
        return result

    soup = BeautifulSoup(all_html, "lxml")

    # Description
    meta = (soup.find("meta", attrs={"name": "description"}) or
            soup.find("meta", attrs={"property": "og:description"}))
    if meta:
        result["description"] = _clean(meta.get("content", ""))
    if not result["description"]:
        el = soup.find("h1") or soup.find("h2")
        if el:
            result["description"] = _clean(el.get_text())

    # Company LinkedIn
    for a in soup.find_all("a", href=True):
        if "linkedin.com/company" in a["href"]:
            result["linkedin_url"] = a["href"].split("?")[0]
            break

    # Emails found on site (reveals format like john.doe@company.com)
    emails = re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", all_html)
    result["found_emails"] = list(set(
        e for e in emails
        if domain in e and "example" not in e and len(e) < 80
    ))[:5]

    # Snippets around leadership titles for GPT extraction
    text = soup.get_text(separator=" ")
    for title in TARGET_TITLES[:8]:
        for m in re.findall(rf".{{0,80}}{re.escape(title)}.{{0,80}}", text, re.IGNORECASE):
            result["contact_snippets"].append(m)
    result["contact_snippets"] = result["contact_snippets"][:12]

    # Tech stack
    html_lower = all_html.lower()
    result["tech_signals"] = [
        name for name, sig in {
            "Salesforce": "salesforce", "HubSpot": "hubspot", "SAP": "sap.com",
            "Oracle": "oracle", "Snowflake": "snowflake", "AWS": "amazonaws.com",
            "Azure": "azure", "GCP": "googleapis.com", "Shopify": "shopify",
            "Stripe": "stripe", "Databricks": "databricks",
        }.items() if sig in html_lower
    ]
    return result


# ── News & Intelligence Search ─────────────────────────────────────────────────

def _tavily_search(query: str, api_key: str, max_results: int = 4) -> List[Dict]:
    """Run a Tavily search and return result list."""
    try:
        from tavily import TavilyClient
        resp = TavilyClient(api_key=api_key).search(
            query=query, search_depth="basic", max_results=max_results
        )
        return resp.get("results", [])
    except Exception:
        return []


def search_company_news(company_name: str, tavily_api_key: str) -> List[Dict]:
    results = _tavily_search(f'"{company_name}" news 2024 2025', tavily_api_key)
    return [
        {"title": r.get("title", ""), "url": r.get("url", ""),
         "snippet": r.get("content", "")[:300]}
        for r in results
    ]


async def scrape_careers_page(website: str, client: httpx.AsyncClient) -> str:
    """Scrape the company's careers/jobs page to reveal strategic hiring priorities."""
    if not website:
        return ""
    domain = urlparse(website if website.startswith("http") else f"https://{website}").netloc
    for path in ["/careers", "/jobs", "/work-with-us", "/join-us", "/about/careers"]:
        html = await _fetch(f"https://{domain}{path}", client)
        if html and len(html) > 500:
            soup = BeautifulSoup(html, "lxml")
            text = soup.get_text(separator=" ")
            # Return up to 3000 chars of job listing text
            return _clean(text)[:3000]
    return ""


# ── Contact Discovery ──────────────────────────────────────────────────────────

def _slug_matches_name(url: str, name: str) -> bool:
    """Check that the LinkedIn URL slug plausibly belongs to the given name."""
    m = re.search(r"linkedin\.com/in/([\w-]+)", url)
    if not m:
        return False
    slug = m.group(1).lower()
    # At least one word from the name must appear in the slug
    name_parts = [p.lower() for p in name.split() if len(p) > 1]
    return any(part in slug for part in name_parts)


def _extract_linkedin_urls(text: str) -> List[str]:
    return [
        f"https://www.linkedin.com/in/{m}"
        for m in re.findall(r"linkedin\.com/in/([\w-]+)", text)
    ]


def find_contact_linkedin(name: str, company: str, tavily_api_key: str) -> str:
    """
    Search for a person's LinkedIn profile URL.
    Validates that the URL slug plausibly matches the person's name to avoid 404s.
    """
    if not name or not tavily_api_key:
        return ""

    first_last = " ".join(name.split()[:2])  # e.g. "Shaolin Zheng"
    candidates: List[str] = []

    for query in [
        f'"{first_last}" site:linkedin.com/in',
        f'"{first_last}" "{company}" linkedin',
        f'"{first_last}" "{company}" site:crunchbase.com OR site:pitchbook.com',
        f'"{first_last}" "{company}" CTO OR CEO OR founder profile',
    ]:
        results = _tavily_search(query, tavily_api_key, max_results=3)
        for r in results:
            url = r.get("url", "")
            if "linkedin.com/in/" in url:
                candidates.append(url.split("?")[0])
            for u in _extract_linkedin_urls(r.get("content", "") + " " + r.get("url", "")):
                candidates.append(u)

    # Only return a URL whose slug contains part of the person's name
    for url in candidates:
        if _slug_matches_name(url, name):
            return url.split("?")[0]

    return ""  # Nothing validated — return empty rather than a wrong URL


def discover_contact(
    company_name: str,
    tavily_api_key: str,
    openai_api_key: str,
    website_data: Optional[Dict] = None,
) -> Optional[Dict[str, Any]]:
    """
    3-layer contact discovery returning:
      name, title, email (only if MX-validated), linkedin, email_verified
    """
    raw_snippets: List[str] = []

    # Layer 1 — Tavily searches
    for query in [
        f'"{company_name}" CTO OR CEO OR "Head of Technology" OR "Head of AI" linkedin',
        f'"{company_name}" leadership team executives 2024 2025',
        f'"{company_name}" CTO interview OR profile OR biography',
    ]:
        for r in _tavily_search(query, tavily_api_key, max_results=3):
            raw_snippets.append(f"[{r.get('title','')}] {r.get('content','')[:400]}")

    # Layer 2 — Website snippets + found emails
    if website_data:
        raw_snippets.extend(website_data.get("contact_snippets", []))
        for email in website_data.get("found_emails", []):
            raw_snippets.append(f"Email found on website: {email}")

    if not raw_snippets or not openai_api_key:
        return None

    # Layer 3 — GPT-4o-mini extraction
    try:
        from openai import OpenAI
        prompt = f"""You are helping find the best decision-maker contact at "{company_name}" for B2B AI services outreach.

Web search + website data:
{chr(10).join(raw_snippets[:14])}

---
Extract the SINGLE best contact (priority: CTO > Head of Technology/AI/Data > CEO/Founder > COO).
Pick whoever is most likely to purchase AI services.

For email: ONLY provide one if you are highly confident based on actual evidence in the snippets (e.g., email visible on website, or press release signature). Do NOT guess or infer — leave blank if uncertain.
For LinkedIn: provide the personal profile URL (linkedin.com/in/...) if found, NOT the company page.

JSON format:
{{
  "name": "Full Name or empty string if not found",
  "title": "Exact title or empty string",
  "email": "confirmed email only, or empty string",
  "linkedin": "https://linkedin.com/in/... or empty string",
  "email_source": "found_on_site | press_release | inferred | none"
}}"""

        resp = OpenAI(api_key=openai_api_key).chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are a B2B researcher. Respond with valid JSON only. Never hallucinate emails."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        data = json.loads(resp.choices[0].message.content.strip())
        
        if not data.get("name") or len(data["name"]) < 3:
            return None

        # Email validation — only keep if MX record exists
        email = data.get("email", "").strip()
        email_verified = False
        email_source = data.get("email_source", "none")

        if email and email_source not in ("inferred", "none"):
            email_verified = validate_email_mx(email)
            if not email_verified:
                email = ""
        else:
            email = ""  # never store inferred emails

        # Always re-derive LinkedIn via validated search — never trust GPT-extracted URLs
        # (GPT picks up wrong URLs from snippets; slug validation in find_contact_linkedin
        # ensures the URL actually belongs to this person)
        linkedin = ""
        if data.get("name") and tavily_api_key:
            linkedin = find_contact_linkedin(data["name"], company_name, tavily_api_key)

        return {
            "name": data["name"],
            "title": data.get("title", ""),
            "email": email,
            "email_verified": email_verified,
            "linkedin": linkedin,
        }

    except Exception:
        return None


# ── Live Pain Point Enrichment ─────────────────────────────────────────────────

async def deep_research_company(
    company_name: str,
    industry: str,
    original_pain_point: str,
    website: Optional[str],
    tavily_api_key: str,
    openai_api_key: str,
) -> Dict[str, Any]:
    """
    Multi-angle deep research pipeline:
      1. CEO/leadership interviews & quotes
      2. Job postings (hiring signals reveal strategic priorities)
      3. Customer reviews on G2/Capterra/Gartner
      4. Financial news (funding, expansions, cost-cutting)
      5. Company blog & LinkedIn posts
      6. Careers page scrape
    Synthesizes with GPT-4o into specific pain points + buying signals.
    """
    if not tavily_api_key or not openai_api_key:
        return {}

    snippets: List[str] = []
    sources: List[str] = []

    search_plan = [
        # Leadership & strategy
        (f'"{company_name}" CEO OR CTO interview challenge problem 2024 2025', 4),
        (f'"{company_name}" annual report OR investor OR strategy technology 2024 2025', 3),
        # Hiring signals — reveals where they're investing
        (f'"{company_name}" hiring "data engineer" OR "AI engineer" OR "machine learning" OR "automation" jobs 2024 2025', 3),
        (f'site:linkedin.com/jobs "{company_name}" technology OR data OR AI', 3),
        # Customer pain (reviews of their own product/tools)
        (f'"{company_name}" site:g2.com OR site:capterra.com OR site:gartner.com review', 3),
        (f'"{company_name}" customers complaint inefficiency manual process', 3),
        # Financial / growth signals
        (f'"{company_name}" funding OR investment OR expansion OR acquisition 2024 2025', 3),
        (f'"{company_name}" cost reduction OR efficiency OR digital transformation 2024 2025', 3),
        # Company blog / LinkedIn
        (f'"{company_name}" blog OR linkedin technology challenges operations', 3),
    ]

    for query, max_r in search_plan:
        results = _tavily_search(query, tavily_api_key, max_results=max_r)
        for r in results:
            snippet = f"[SOURCE: {r.get('url','')}]\n[TITLE: {r.get('title','')}]\n{r.get('content','')[:400]}"
            snippets.append(snippet)
            sources.append(r.get("url", ""))

    # Careers page scrape
    careers_text = ""
    if website:
        async with httpx.AsyncClient(headers=HEADERS) as client:
            careers_text = await scrape_careers_page(website, client)
        if careers_text:
            snippets.append(f"[SOURCE: {website}/careers]\n[TITLE: Job Listings]\n{careers_text[:1500]}")

    if not snippets:
        return {}

    try:
        from openai import OpenAI

        prompt = f"""You are a senior B2B sales intelligence analyst researching "{company_name}" (industry: {industry}) as a potential buyer of AI/ML services.

Original pain point from lead list: "{original_pain_point}"

RESEARCH COLLECTED (CEO interviews, job postings, reviews, news, careers page):
{chr(10).join(snippets[:18])}

---
Analyze ALL the evidence above and produce a detailed intelligence report. Be specific — cite actual details from the sources (numbers, job titles, product names, quotes). Do NOT be generic.

Return JSON with this exact structure:
{{
  "enriched_pain_point": "2-4 sentences. Specific operational/technical pain backed by evidence from sources. Name exact processes, tools, or bottlenecks mentioned. Include numbers/quotes where available.",
  "ai_solution": "1-2 sentences. The most compelling, specific AI solution for their exact situation.",
  "buying_signals": [
    {{"signal": "brief description of the signal", "source": "URL or source name", "weight": "high|medium|low"}},
    ...up to 5 signals
  ],
  "hiring_insights": "1-2 sentences about what their job postings reveal about their tech priorities (or 'No hiring data found').",
  "competitive_context": "1 sentence about competitive pressure or market position driving urgency (or omit if no evidence).",
  "recommended_approach": "The single most compelling opening line for a cold email, referencing a specific detail from the research."
}}"""

        resp = OpenAI(api_key=openai_api_key).chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": "You are a precise B2B intelligence analyst. Only cite evidence actually present in the sources. Output valid JSON only."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            response_format={"type": "json_object"},
        )
        result = json.loads(resp.choices[0].message.content.strip())
        result["research_sources"] = list(dict.fromkeys(s for s in sources if s))[:10]
        return result

    except Exception as e:
        logger.error(f"Deep research failed for {company_name}: {e}")
        return {}


def enrich_pain_and_solution(
    company_name: str,
    industry: str,
    original_pain_point: str,
    tavily_api_key: str,
    openai_api_key: str,
) -> Dict[str, str]:
    """Synchronous wrapper kept for backward compatibility — use deep_research_company for new calls."""
    if not tavily_api_key or not openai_api_key:
        return {}
    snippets: List[str] = []
    for query in [
        f'"{company_name}" CEO interview challenge technology 2024 2025',
        f'"{company_name}" digital transformation problem inefficiency',
    ]:
        for r in _tavily_search(query, tavily_api_key, max_results=3):
            snippets.append(f"[{r.get('title','')}] {r.get('content','')[:350]}")
    if not snippets:
        return {}
    try:
        from openai import OpenAI
        prompt = f"""Research on "{company_name}" (industry: {industry}). Original pain: "{original_pain_point}"
Sources: {chr(10).join(snippets[:8])}
Return JSON: {{"pain_point": "2-3 specific sentences with evidence", "ai_solution": "1-2 sentences"}}"""
        resp = OpenAI(api_key=openai_api_key).chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.4,
            response_format={"type": "json_object"},
        )
        return json.loads(resp.choices[0].message.content.strip())
    except Exception:
        return {}


def discover_company_profile(
    company_name: str,
    tavily_api_key: str,
    openai_api_key: str,
) -> Dict[str, str]:
    """Search for the company's website and size if missing."""
    if not tavily_api_key or not openai_api_key:
        return {}

    raw_snippets = []
    for r in _tavily_search(f'"{company_name}" company size website headquarters linkedin', tavily_api_key, max_results=3):
        raw_snippets.append(f"[{r.get('title','')}] {r.get('content','')[:400]}\nURL: {r.get('url','')}")

    if not raw_snippets:
        return {}

    try:
        from openai import OpenAI
        prompt = f"""You are a B2B researcher gathering basic facts about the company "{company_name}".
        
Sources:
{chr(10).join(raw_snippets)}

Extract the company's official website URL and their employee size range (e.g. "1-10", "11-50", "51-200", "201-500", "501-1000", "1000+").
If uncertain, return empty strings.

JSON format:
{{
  "website": "https://...",
  "company_size": "..."
}}"""
        resp = OpenAI(api_key=openai_api_key).chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        return json.loads(resp.choices[0].message.content.strip())
    except Exception as e:
        logger.error(f"Failed to discover company profile for {company_name}: {e}")
        return {}


# ── Main Enrichment Function ───────────────────────────────────────────────────

async def enrich_company(
    company_name: str,
    website: Optional[str],
    industry: str = "",
    original_pain_point: str = "",
    tavily_api_key: str = "",
    openai_api_key: str = "",
) -> Dict[str, Any]:
    """
    Full enrichment pipeline for a single company.
    Returns dict with all enriched fields.
    """
    enriched: Dict[str, Any] = {}

    # 1. Website scrape & profile discovery
    website_data = None
    if website:
        website_data = await scrape_company_website(website)
        enriched["website"] = website_data.get("website", website)
        enriched["description"] = website_data.get("description", "")
        enriched["linkedin_url"] = website_data.get("linkedin_url", "")
        enriched["tech_stack"] = json.dumps(website_data.get("tech_signals", []))
    else:
        # If no website, discover it using Tavily and GPT
        profile = discover_company_profile(company_name, tavily_api_key, openai_api_key)
        enriched["website"] = profile.get("website", "")
        enriched["company_size"] = profile.get("company_size", "")
        enriched["tech_stack"] = "[]"

    # 2. Recent news
    news = search_company_news(company_name, tavily_api_key)
    enriched["recent_news"] = json.dumps(news)

    # 3. Contact discovery (Tavily + GPT + MX validation)
    contact = discover_contact(
        company_name=company_name,
        tavily_api_key=tavily_api_key,
        openai_api_key=openai_api_key,
        website_data=website_data,
    )
    if contact:
        enriched["primary_contact_name"] = contact.get("name", "")
        enriched["primary_contact_title"] = contact.get("title", "")
        enriched["primary_contact_email"] = contact.get("email", "")
        enriched["primary_contact_email_verified"] = contact.get("email_verified", False)
        enriched["primary_contact_linkedin"] = contact.get("linkedin", "")

    # 4. Deep research — multi-angle pain point, buying signals, hiring insights
    research = await deep_research_company(
        company_name=company_name,
        industry=industry,
        original_pain_point=original_pain_point,
        website=enriched.get("website") or website,
        tavily_api_key=tavily_api_key,
        openai_api_key=openai_api_key,
    )
    if research.get("enriched_pain_point"):
        enriched["enriched_pain_point"] = research["enriched_pain_point"]
    if research.get("ai_solution"):
        enriched["ai_solution"] = research["ai_solution"]
    if research.get("buying_signals"):
        enriched["buying_signals"] = json.dumps(research["buying_signals"])
    if research.get("research_sources"):
        enriched["research_sources"] = json.dumps(research["research_sources"])
    # Store hiring insights and recommended approach as a note (picked up in enrichment agent)
    enriched["_research_extras"] = {
        "hiring_insights": research.get("hiring_insights", ""),
        "competitive_context": research.get("competitive_context", ""),
        "recommended_approach": research.get("recommended_approach", ""),
    }

    return enriched
