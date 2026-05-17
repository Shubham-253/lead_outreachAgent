"""
Follow-up Agent — sends follow-up emails at appropriate intervals.
Checks leads that were emailed and sends FU1 after 4 days, FU2 after 9 days.
"""
import logging
from datetime import datetime, timedelta

from sqlalchemy.orm import Session
from sqlalchemy import and_

from models import Lead, LeadStatus, EmailDraft, OutreachEvent, OutreachChannel
from tools.email_sender import SMTPSender
from config import settings

logger = logging.getLogger(__name__)


class FollowUpAgent:
    """
    Monitors EMAIL_SENT leads and sends follow-up sequences on schedule.
    """

    def __init__(self, db_session: Session):
        self.session = db_session
        self.mailer = SMTPSender(
            smtp_server=settings.smtp_server,
            smtp_port=settings.smtp_port,
            smtp_username=settings.smtp_username,
            smtp_password=settings.smtp_password,
        )

    def run(self, dry_run: bool = False) -> dict:
        """Check all leads due for follow-up and send emails."""
        now = datetime.utcnow()
        fu1_due = now - timedelta(days=4)
        fu2_due = now - timedelta(days=9)

        sent_fu1, sent_fu2, skipped = 0, 0, 0

        # ── Follow-up 1 ────────────────────────────────────────────────
        fu1_leads = self._get_leads_for_followup("initial", fu1_due, LeadStatus.EMAIL_SENT)
        for lead in fu1_leads:
            draft = self._get_unsent_draft(lead.id, "followup_1")
            if draft and lead.primary_contact_email:
                if dry_run:
                    logger.info(f"  [DRY RUN FU1] {lead.company_name}")
                else:
                    self._send_draft(lead, draft, "followup_1_sent")
                lead.status = LeadStatus.FOLLOWED_UP
                sent_fu1 += 1
            else:
                skipped += 1

        # ── Follow-up 2 ────────────────────────────────────────────────
        fu2_leads = self._get_leads_for_followup("followup_1", fu2_due, LeadStatus.FOLLOWED_UP)
        for lead in fu2_leads:
            draft = self._get_unsent_draft(lead.id, "followup_2")
            if draft and lead.primary_contact_email:
                if dry_run:
                    logger.info(f"  [DRY RUN FU2] {lead.company_name}")
                else:
                    self._send_draft(lead, draft, "followup_2_sent")
                sent_fu2 += 1
            else:
                skipped += 1

        self.session.commit()
        summary = {"fu1_sent": sent_fu1, "fu2_sent": sent_fu2, "skipped": skipped}
        logger.info(f"Follow-up complete: {summary}")
        return summary

    def _get_leads_for_followup(self, last_email_type: str, cutoff: datetime, status: str) -> list:
        """Get leads whose last sent email of `last_email_type` was sent before `cutoff`."""
        sent_drafts = (
            self.session.query(EmailDraft)
            .filter(
                and_(
                    EmailDraft.email_type == last_email_type,
                    EmailDraft.is_sent == True,
                    EmailDraft.sent_at <= cutoff,
                )
            )
            .all()
        )
        lead_ids = [d.lead_id for d in sent_drafts]

        return (
            self.session.query(Lead)
            .filter(Lead.id.in_(lead_ids))
            .filter(Lead.status == status)
            .all()
        )

    def _get_unsent_draft(self, lead_id: int, email_type: str) -> EmailDraft:
        return (
            self.session.query(EmailDraft)
            .filter(EmailDraft.lead_id == lead_id)
            .filter(EmailDraft.email_type == email_type)
            .filter(EmailDraft.is_sent == False)
            .first()
        )

    def _send_draft(self, lead: Lead, draft: EmailDraft, event_type: str):
        result = self.mailer.send_email(
            to=lead.primary_contact_email,
            subject=draft.subject,
            body=draft.body,
            sender_name=settings.sender_name,
            sender_email=settings.sender_email,
        )
        draft.is_sent = True
        draft.sent_at = datetime.utcnow()
        draft.gmail_message_id = result.get("id", "")

        self.session.add(OutreachEvent(
            lead_id=lead.id,
            channel=OutreachChannel.EMAIL,
            event_type=event_type,
            notes=f"Subject: {draft.subject}",
        ))
        logger.info(f"  ✓ {event_type} → {lead.company_name}")
