"""
Reply Handler Agent — reads Gmail inbox, classifies replies, and auto-responds.
"""
import json
import logging
import re
from datetime import datetime

from openai import OpenAI
from sqlalchemy.orm import Session

from models import Lead, LeadStatus, OutreachEvent, OutreachChannel, ReplyClassification, LeadNote
from tools.email_sender import SMTPSender
from tools.email_reader import IMAPReader
from config import settings

logger = logging.getLogger(__name__)


CLASSIFY_PROMPT = """
Classify this email reply from a prospect. 

Reply from: {sender}
Subject: {subject}
Body:
{body}

Choose ONE classification:
- "interested" — they want to learn more, asked questions, or agreed to a call
- "not_now" — busy, timing not right, will revisit later (keep in nurture)
- "referral" — they suggested a different contact person
- "not_relevant" — wrong person or company, irrelevant
- "unsubscribe" — they don't want more emails (explicit opt-out)
- "unknown" — unclear intent

Also determine: should we auto-respond?
- If "interested" → auto-respond with meeting booking link
- If "not_now" → auto-respond with a gracious acknowledgment
- If "unsubscribe" → just log it
- Otherwise → no auto-response needed

Respond ONLY as valid JSON:
{{
  "classification": "...",
  "confidence": <0.0-1.0>,
  "reason": "...",
  "auto_respond": true/false,
  "auto_response_body": "..." or null
}}
"""


class ReplyHandlerAgent:
    """
    Monitors Gmail inbox for replies to outreach emails,
    classifies them with Gemini, and auto-responds where appropriate.
    """

    def __init__(self, db_session: Session):
        self.session = db_session
        self.reader = IMAPReader(
            imap_server=settings.imap_server,
            imap_port=settings.imap_port,
            imap_username=settings.smtp_username,  # Typically same as SMTP
            imap_password=settings.smtp_password,
        )
        self.mailer = SMTPSender(
            smtp_server=settings.smtp_server,
            smtp_port=settings.smtp_port,
            smtp_username=settings.smtp_username,
            smtp_password=settings.smtp_password,
        )
        self.client = OpenAI(api_key=settings.openai_api_key)

    def run(self, max_emails: int = 20) -> dict:
        """
        Process unread inbox messages.
        """
        emails = self.reader.list_unread_replies(
            max_results=max_emails,
        )

        logger.info(f"Processing {len(emails)} unread replies...")
        classified, responded, unmatched = 0, 0, 0

        for email in emails:
            try:
                result = self._process_reply(email)
                if result["matched"]:
                    classified += 1
                    if result["responded"]:
                        responded += 1
                    
                    # Mark as read ONLY if it belongs to a lead
                    self.reader.mark_as_read(email["id"])
                else:
                    unmatched += 1
            except Exception as e:
                logger.warning(f"  Failed processing reply from {email.get('from', '?')}: {e}")

        self.session.commit()
        summary = {"classified": classified, "responded": responded, "unmatched": unmatched}
        logger.info(f"Reply handling complete: {summary}")
        return summary

    def _process_reply(self, email: dict) -> dict:
        sender = email.get("from", "")
        body = email.get("body", "")
        subject = email.get("subject", "")

        # Try to match to a lead by email address
        sender_email = re.search(r'[\w.+-]+@[\w-]+\.[\w.]+', sender)
        lead = None
        if sender_email:
            lead = (
                self.session.query(Lead)
                .filter(Lead.primary_contact_email.ilike(sender_email.group()))
                .first()
            )

        if not lead:
            return {"matched": False, "responded": False}

        # Classify with Gemini ONLY if it's a known lead
        analysis = self._classify(sender, subject, body)
        classification = analysis.get("classification", ReplyClassification.UNKNOWN)
        logger.info(f"  Reply from {sender}: {classification} (confidence={analysis.get('confidence', 0):.2f})")

        # Update lead status
        if classification == "interested":
            lead.status = LeadStatus.MEETING_BOOKED
        elif classification == "unsubscribe":
            lead.status = LeadStatus.UNSUBSCRIBED
        elif classification == "not_now":
            pass  # Keep current status

        # Log the event
        self.session.add(OutreachEvent(
            lead_id=lead.id,
            channel=OutreachChannel.EMAIL,
            event_type="replied",
            reply_text=body[:1000],
            reply_classification=classification,
            notes=f"Classified as: {classification}. Reason: {analysis.get('reason', '')}",
        ))

        # Add note
        self.session.add(LeadNote(
            lead=lead,
            content=f"Reply received ({classification}): {body[:500]}",
            author="Reply Handler Agent",
        ))

        # Auto-respond
        responded = False
        if analysis.get("auto_respond") and analysis.get("auto_response_body") and lead.primary_contact_email:
            try:
                # Add Calendly link if interested
                response_body = analysis["auto_response_body"]
                if classification == "interested" and settings.company_calendly_url:
                    response_body += f"\n\nYou can book a time directly here: {settings.company_calendly_url}"

                self.mailer.send_email(
                    to=lead.primary_contact_email,
                    subject=f"Re: {subject}",
                    body=response_body,
                    sender_name=settings.sender_name,
                    sender_email=settings.sender_email,
                    reply_to=None,
                )
                responded = True
                logger.info(f"  ✓ Auto-responded to {lead.company_name}")
            except Exception as e:
                logger.warning(f"  Could not auto-respond: {e}")

        return {"matched": True, "responded": responded, "classification": classification}

    def _classify(self, sender: str, subject: str, body: str) -> dict:
        prompt = CLASSIFY_PROMPT.format(
            sender=sender,
            subject=subject,
            body=body[:2000],
        )
        response = self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are an email classification expert. Respond with valid JSON only."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        return json.loads(response.choices[0].message.content.strip())
