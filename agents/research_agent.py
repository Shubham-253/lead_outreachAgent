"""
Research & Fit-Score Agent — scores each lead 0–100 using OpenAI GPT-4o-mini.
High-scoring leads get prioritized for outreach.
"""
import json
import logging
import re
import time
from typing import Optional

from openai import OpenAI
from sqlalchemy.orm import Session

from models import Lead, LeadStatus
from config import settings

logger = logging.getLogger(__name__)

INTER_REQUEST_DELAY = 0.5   # GPT-4o-mini has generous rate limits
MAX_RETRIES = 3


SCORING_PROMPT = """
You are an expert B2B sales analyst for an AI services company called "{company_name}".

Company services: {services}
Company tagline: {tagline}

Evaluate this lead and provide a fit score from 0 to 100.

LEAD DETAILS:
- Company: {lead_company}
- Industry: {industry}
- Region: {region}
- Company Size: {company_size}
- Pain Point: {pain_point}
- AI Opportunity identified: {ai_solution}
- Recent News: {recent_news}
- Description: {description}
- Tech Stack: {tech_stack}
- Buying Signals: {buying_signals}

SCORING CRITERIA:
1. Pain point alignment to our AI services (35 points) — does their pain map to what we sell?
2. AI readiness signals (25 points) — are they ready to adopt AI? Any tech stack signals?
3. Budget / size signals (20 points) — do they have budget for AI services?
4. Urgency signals (20 points) — buying signals, recent funding, hiring for AI/data roles, competitive pressure?

Respond ONLY with valid JSON in this exact format:
{{
  "score": <number 0-100>,
  "priority": "<low|medium|high>",
  "alignment_summary": "<1-2 sentence explanation of why this lead is a good/bad fit, referencing specific evidence>",
  "recommended_service": "<which of our services best matches their needs>",
  "key_talking_point": "<the single most compelling angle for our pitch, referencing a specific buying signal or pain point detail>"
}}
"""


class ResearchAgent:
    """
    Uses OpenAI GPT-4o-mini to score leads 0–100 and set their priority.
    """

    def __init__(self, db_session: Session):
        self.session = db_session
        self.client = OpenAI(api_key=settings.openai_api_key)

    def run(self, limit: int = 97) -> dict:
        """Score all NEW or ENRICHED leads."""
        leads = (
            self.session.query(Lead)
            .filter(Lead.status.in_([LeadStatus.ENRICHED, LeadStatus.NEW]))
            .order_by(Lead.id)
            .limit(limit)
            .all()
        )

        logger.info(f"Scoring {len(leads)} leads with GPT-4o-mini...")
        scored, failed = 0, 0

        for i, lead in enumerate(leads):
            try:
                result = self._score_lead_with_retry(lead)
                lead.fit_score = result["score"]
                lead.priority = result["priority"]
                lead.fit_score_reason = json.dumps(result)

                lead.status = LeadStatus.SKIPPED if result["score"] < 30 else LeadStatus.SCORED
                self.session.commit()
                scored += 1
                logger.info(
                    f"  [{i+1}/{len(leads)}] {lead.company_name}: "
                    f"{result['score']}/100 [{result['priority']}] — {result['recommended_service']}"
                )
                time.sleep(INTER_REQUEST_DELAY)

            except Exception as e:
                logger.warning(f"  Failed to score {lead.company_name}: {e}")
                failed += 1

        return {"scored": scored, "failed": failed}

    def _score_lead_with_retry(self, lead: Lead) -> dict:
        for attempt in range(MAX_RETRIES):
            try:
                return self._score_lead(lead)
            except Exception as e:
                if "429" in str(e) and attempt < MAX_RETRIES - 1:
                    wait = 30 * (attempt + 1)
                    logger.warning(f"  Rate limited, waiting {wait}s...")
                    time.sleep(wait)
                else:
                    raise
        raise RuntimeError(f"Max retries exceeded for {lead.company_name}")

    def _score_lead(self, lead: Lead) -> dict:
        news_str = "No recent news"
        if lead.recent_news:
            try:
                news = json.loads(lead.recent_news)
                news_str = "; ".join(n.get("title", "") for n in news[:3]) if news else news_str
            except Exception:
                pass

        buying_signals_str = "None found"
        if getattr(lead, "buying_signals", None):
            try:
                signals = json.loads(lead.buying_signals)
                buying_signals_str = "; ".join(
                    f"{s.get('signal','')} [{s.get('weight','').upper()}]" for s in signals
                )
            except Exception:
                pass

        prompt = SCORING_PROMPT.format(
            company_name=settings.company_name,
            services=", ".join(settings.services_list),
            tagline=settings.company_tagline,
            lead_company=lead.company_name,
            industry=lead.industry or "Unknown",
            region=lead.region or "Unknown",
            company_size=lead.company_size or "Unknown",
            pain_point=getattr(lead, "enriched_pain_point", None) or lead.pain_point or "Not specified",
            ai_solution=lead.ai_solution or "Not specified",
            recent_news=news_str,
            description=lead.description or "Not available",
            tech_stack=lead.tech_stack or "Unknown",
            buying_signals=buying_signals_str,
        )

        response = self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are a B2B sales analyst. Always respond with valid JSON only."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            response_format={"type": "json_object"},
        )

        text = response.choices[0].message.content.strip()
        return json.loads(text)
