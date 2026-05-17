"""
Enrichment Agent — gathers additional intelligence for each lead.
Runs: website scraping → news → contact discovery (MX-validated) → pain point enrichment
"""
import asyncio
import json
import logging
import time

from sqlalchemy.orm import Session

from models import Lead, LeadStatus, LeadNote
from tools.web_scraper import enrich_company
from config import settings

logger = logging.getLogger(__name__)


class EnrichmentAgent:
    """
    Full enrichment pipeline per lead:
      1. Website scrape (description, tech, emails)
      2. Tavily news
      3. Contact discovery → MX-validates email before storing
      4. LinkedIn profile search for contact
      5. Live pain point synthesis from CEO interviews / news / blog
    """

    def __init__(self, db_session: Session):
        self.session = db_session

    def run(self, limit: int = 97, force: bool = False) -> dict:
        query = self.session.query(Lead)
        if not force:
            query = query.filter(Lead.status == LeadStatus.NEW)
        else:
            query = query.filter(Lead.status != LeadStatus.UNSUBSCRIBED)

        leads = query.order_by(Lead.id).limit(limit).all()
        logger.info(f"Enriching {len(leads)} leads...")
        enriched_count, failed_count = 0, 0

        for i, lead in enumerate(leads):
            try:
                logger.info(f"  [{i+1}/{len(leads)}] {lead.company_name}")
                data = asyncio.run(enrich_company(
                    company_name=lead.company_name,
                    website=lead.website or None,
                    industry=lead.industry or "",
                    original_pain_point=lead.pain_point or "",
                    tavily_api_key=settings.tavily_api_key,
                    openai_api_key=settings.openai_api_key,
                ))
                self._apply(lead, data)

                if lead.status == LeadStatus.NEW:
                    lead.status = LeadStatus.ENRICHED

                self.session.commit()
                enriched_count += 1

                # Log contact result clearly
                name = data.get("primary_contact_name", "")
                email = data.get("primary_contact_email", "")
                verified = data.get("primary_contact_email_verified", False)
                linkedin = data.get("primary_contact_linkedin", "")
                pain_enriched = bool(data.get("enriched_pain_point"))

                contact_str = name or "not found"
                if email:
                    contact_str += f" <{email}> ✓ MX-valid"
                elif name:
                    contact_str += " (no valid email)"
                if linkedin:
                    contact_str += f" | LinkedIn: {linkedin[:50]}"

                logger.info(f"    Contact: {contact_str}")
                if pain_enriched:
                    logger.info(f"    Pain: {data['enriched_pain_point'][:100]}...")

                time.sleep(1.5)

            except Exception as e:
                logger.warning(f"  Failed: {lead.company_name}: {e}")
                failed_count += 1

        summary = {"processed": len(leads), "enriched": enriched_count, "failed": failed_count}
        logger.info(f"Enrichment complete: {summary}")
        return summary

    def enrich_one(self, lead_id: int) -> Lead:
        lead = self.session.get(Lead, lead_id)
        if not lead:
            raise ValueError(f"Lead {lead_id} not found")
        data = asyncio.run(enrich_company(
            lead.company_name, lead.website, lead.industry or "",
            lead.pain_point or "", settings.tavily_api_key, settings.openai_api_key,
        ))
        self._apply(lead, data)
        if lead.status == LeadStatus.NEW:
            lead.status = LeadStatus.ENRICHED
        self.session.commit()
        return lead

    def _apply(self, lead: Lead, data: dict):
        """Merge enrichment data — never overwrite existing good data."""
        # Basic fields: only fill if empty
        for field in ["website", "linkedin_url", "description", "tech_stack", "recent_news", "company_size", "ai_solution"]:
            val = data.get(field)
            if val and not getattr(lead, field, None):
                setattr(lead, field, val)

        # Contact fields: fill if empty (allow overwrite if previously blank)
        for field in ["primary_contact_name", "primary_contact_title",
                      "primary_contact_email", "primary_contact_linkedin"]:
            val = data.get(field)
            if val and not getattr(lead, field, None):
                setattr(lead, field, val)

        # Verified flag: always update
        if "primary_contact_email_verified" in data:
            lead.primary_contact_email_verified = data["primary_contact_email_verified"]

        # Enriched pain point: always update (it's always live-sourced)
        ep = data.get("enriched_pain_point")
        if ep:
            lead.enriched_pain_point = ep

        # Buying signals + research sources: always update
        if data.get("buying_signals"):
            lead.buying_signals = data["buying_signals"]
        if data.get("research_sources"):
            lead.research_sources = data["research_sources"]

        # Deep research extras → LeadNote
        extras = data.get("_research_extras", {})
        extra_parts = []
        if extras.get("hiring_insights"):
            extra_parts.append(f"💼 Hiring insights: {extras['hiring_insights']}")
        if extras.get("competitive_context"):
            extra_parts.append(f"⚔️ Competitive context: {extras['competitive_context']}")
        if extras.get("recommended_approach"):
            extra_parts.append(f"🎯 Recommended opening: {extras['recommended_approach']}")
        if extra_parts:
            self.session.add(LeadNote(
                lead=lead,
                content="\n".join(extra_parts),
                author="Research Agent",
            ))

        # News note
        news_items = json.loads(data.get("recent_news", "[]") or "[]")
        if news_items:
            self.session.add(LeadNote(
                lead=lead,
                content="Recent news:\n" + "\n".join(
                    f"• {n['title']} — {n['url']}" for n in news_items[:3]
                ),
                author="Enrichment Agent",
            ))
