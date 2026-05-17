"""
Personalization Agent — generates hyper-personalized cold outreach using OpenAI GPT-4o-mini.
Creates initial email + 2 follow-ups per lead.
"""
import json
import logging
import time
from typing import Optional

from openai import OpenAI
from sqlalchemy.orm import Session

from models import Lead, LeadStatus, EmailDraft
from config import settings

logger = logging.getLogger(__name__)

INTER_CALL_DELAY = 0.3   # GPT-4o-mini is generous on rate limits
MAX_RETRIES = 3


# ── Email prompt templates ──────────────────────────────────────────────────

INITIAL_EMAIL_PROMPT = """
You are a senior B2B sales consultant writing a cold email on behalf of {sender_name} from {company_name}.

ABOUT US:
- Company: {company_name}
- Tagline: {tagline}
- Services: {services}
- Website: {website}
- Calendly: {calendly}

LEAD DETAILS:
- Company: {lead_company}
- Industry: {industry}
- Region: {region}
- Their pain point: {pain_point}
- Best-fit AI solution for them: {ai_solution}
- Contact: {contact_name} ({contact_title})
- Recent company news: {recent_news}
- Recommended service for them: {recommended_service}
- Key talking point: {key_talking_point}

INSTRUCTIONS:
Write a SHORT (5-7 sentences max), highly personalized cold email that:
1. Opens with a specific reference to them (not generic flattery) — use their recent news or specific pain point
2. Clearly connects their pain point to our relevant service (1-2 sentences)
3. Includes ONE specific outcome/result (e.g., "companies like yours reduced manual work by 60%")
4. Ends with a SOFT call to action — offer a 15-min call, not a hard sell
5. Ends with exactly this signature (no brackets, no placeholders):
   Best regards,
   {sender_name}
   {company_name}
6. Sounds human, warm, and consultative — NOT like a mass email
7. Uses the contact's first name if available

Also generate a compelling subject line (under 50 chars).

Respond with JSON: {{"subject": "...", "body": "..."}}
"""

FOLLOWUP_1_PROMPT = """
You are writing a SHORT follow-up email (3-4 sentences) to {lead_company}.
This is follow-up #1 (sent ~4 days after the initial email).

Context:
- Initial email was about: {pain_point} and how {company_name} can help with {recommended_service}
- Contact first name: {contact_name}
- Their industry: {industry}

Write a brief follow-up that:
1. Acknowledges they might be busy (not passive-aggressive)
2. Adds ONE new piece of value (a relevant insight, stat, or brief case study hint)
3. Repeats the soft CTA (15-min call)
4. Is genuinely warm and short
5. Ends with exactly this signature (no brackets, no placeholders):
   Best regards,
   {sender_name}
   {company_name}

Generate a different subject line from the original.

Respond with JSON: {{"subject": "...", "body": "..."}}
"""

FOLLOWUP_2_PROMPT = """
You are writing a FINAL follow-up email (2-3 sentences) to {lead_company}.
This is follow-up #2 — the "breakup email" (sent ~9 days after initial).

Context:
- Last attempt to connect with {contact_name} at {lead_company}
- Original topic: {pain_point} / {recommended_service}

Write a brief, gracious final follow-up that:
1. Acknowledges timing might not be right
2. Leaves the door open for the future
3. Offers one last easy action (reply "not interested" to close the loop)
4. Is warm and professional — no guilt-tripping
5. Ends with exactly this signature (no brackets, no placeholders):
   Warm regards,
   {sender_name}
   {company_name}

Respond with JSON: {{"subject": "...", "body": "..."}}
"""


class PersonalizationAgent:
    """
    Generates personalized email drafts for each SCORED lead.
    Creates initial email + 2 follow-ups using GPT-4o-mini.
    """

    def __init__(self, db_session: Session):
        self.session = db_session
        self.client = OpenAI(api_key=settings.openai_api_key)

    def run(self, limit: int = 97) -> dict:
        """Draft emails for scored leads."""
        leads = (
            self.session.query(Lead)
            .filter(Lead.status == LeadStatus.SCORED)
            .filter(Lead.fit_score >= 30)
            .order_by(Lead.fit_score.desc())
            .limit(limit)
            .all()
        )

        logger.info(f"Drafting emails for {len(leads)} leads with GPT-4o-mini...")
        drafted, failed = 0, 0

        for i, lead in enumerate(leads):
            try:
                # Use live-enriched pain point if available (richer than PDF source)
                effective_pain = getattr(lead, "enriched_pain_point", None) or lead.pain_point
                self._draft_for_lead(lead, effective_pain=effective_pain)
                lead.status = LeadStatus.EMAIL_DRAFTED
                self.session.commit()
                drafted += 1
                logger.info(f"  [{i+1}/{len(leads)}] Drafted: {lead.company_name}")
            except Exception as e:
                logger.warning(f"  Failed drafting for {lead.company_name}: {e}")
                failed += 1

        return {"drafted": drafted, "failed": failed}

    def draft_one(self, lead_id: int) -> Lead:
        lead = self.session.get(Lead, lead_id)
        effective_pain = getattr(lead, "enriched_pain_point", None) or lead.pain_point
        self._draft_for_lead(lead, effective_pain=effective_pain)
        lead.status = LeadStatus.EMAIL_DRAFTED
        self.session.commit()
        return lead

    def _draft_for_lead(self, lead: Lead, effective_pain: str = ""):
        score_data = {}
        if lead.fit_score_reason:
            try:
                score_data = json.loads(lead.fit_score_reason)
            except Exception:
                pass

        recent_news_str = "No recent news available"
        if lead.recent_news:
            try:
                items = json.loads(lead.recent_news)
                if items:
                    recent_news_str = items[0]["title"]
            except Exception:
                pass

        contact_name = lead.primary_contact_name or "there"
        first_name = contact_name.split()[0] if contact_name != "there" else "there"
        pain = effective_pain or lead.pain_point or "operational inefficiencies"

        # ── Initial email ──────────────────────────────────────────────
        initial = self._generate(INITIAL_EMAIL_PROMPT.format(
            sender_name=settings.sender_name,
            company_name=settings.company_name,
            tagline=settings.company_tagline,
            services=", ".join(settings.services_list),
            website=settings.company_website,
            calendly=settings.company_calendly_url,
            lead_company=lead.company_name,
            industry=lead.industry or "your industry",
            region=lead.region or "",
            pain_point=pain,
            ai_solution=lead.ai_solution or "AI automation",
            contact_name=first_name,
            contact_title=lead.primary_contact_title or "Leader",
            recent_news=recent_news_str,
            recommended_service=score_data.get("recommended_service", "AI automation"),
            key_talking_point=score_data.get("key_talking_point", ""),
        ))
        self.session.add(EmailDraft(lead=lead, subject=initial["subject"], body=initial["body"], email_type="initial"))

        # ── Follow-up 1 ────────────────────────────────────────────────
        fu1 = self._generate(FOLLOWUP_1_PROMPT.format(
            lead_company=lead.company_name,
            company_name=settings.company_name,
            sender_name=settings.sender_name,
            pain_point=pain,
            recommended_service=score_data.get("recommended_service", "AI solutions"),
            contact_name=first_name,
            industry=lead.industry or "your industry",
        ))
        self.session.add(EmailDraft(lead=lead, subject=fu1["subject"], body=fu1["body"], email_type="followup_1"))

        # ── Follow-up 2 ────────────────────────────────────────────────
        fu2 = self._generate(FOLLOWUP_2_PROMPT.format(
            lead_company=lead.company_name,
            company_name=settings.company_name,
            sender_name=settings.sender_name,
            contact_name=first_name,
            pain_point=pain,
            recommended_service=score_data.get("recommended_service", "AI solutions"),
        ))
        self.session.add(EmailDraft(lead=lead, subject=fu2["subject"], body=fu2["body"], email_type="followup_2"))

    def _generate(self, prompt: str) -> dict:
        """Call GPT-4o-mini with retry on rate limits."""
        for attempt in range(MAX_RETRIES):
            try:
                time.sleep(INTER_CALL_DELAY)
                response = self.client.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[
                        {"role": "system", "content": "You are a B2B sales expert. Respond with valid JSON only."},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.7,
                    response_format={"type": "json_object"},
                )
                return json.loads(response.choices[0].message.content.strip())
            except Exception as e:
                if "429" in str(e) and attempt < MAX_RETRIES - 1:
                    wait = 30 * (attempt + 1)
                    logger.warning(f"  Rate limited, waiting {wait}s...")
                    time.sleep(wait)
                else:
                    raise
        raise RuntimeError("Max retries exceeded")
