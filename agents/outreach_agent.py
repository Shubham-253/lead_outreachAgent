"""
Outreach Agent — sends drafted emails via standard SMTP.
Supports sending to a batch of leads or specific hand-picked leads.
"""
import logging
from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from models import Lead, LeadStatus, EmailDraft, OutreachEvent, OutreachChannel
from tools.email_sender import SMTPSender
from config import settings

logger = logging.getLogger(__name__)

class OutreachAgent:
    """
    Sends drafted initial emails via SMTP.
    """

    def __init__(self, db_session: Session):
        self.session = db_session
        self.mailer = SMTPSender(
            smtp_server=settings.smtp_server,
            smtp_port=settings.smtp_port,
            smtp_username=settings.smtp_username,
            smtp_password=settings.smtp_password,
        )

    def run(self, limit: int = 20, dry_run: bool = False) -> dict:
        """
        Auto-send initial emails for up to `limit` leads.
        """
        leads = (
            self.session.query(Lead)
            .filter(Lead.status == LeadStatus.EMAIL_DRAFTED)
            .filter(Lead.primary_contact_email != "")
            .filter(Lead.primary_contact_email.isnot(None))
            .order_by(Lead.fit_score.desc())
            .limit(limit)
            .all()
        )
        return self._process_leads(leads, dry_run=dry_run)

    def send_specific_leads(self, lead_ids: List[int], dry_run: bool = False, subject_override: str = None, body_override: str = None) -> dict:
        """
        Manually trigger sending for a specific list of lead IDs.
        """
        if not lead_ids:
            return {"sent": 0, "skipped": 0, "failed": 0, "dry_run": dry_run}
            
        leads = (
            self.session.query(Lead)
            .filter(Lead.id.in_(lead_ids))
            .filter(Lead.status == LeadStatus.EMAIL_DRAFTED)
            .all()
        )
        return self._process_leads(leads, dry_run=dry_run, subject_override=subject_override, body_override=body_override)

    def _process_leads(self, leads: List[Lead], dry_run: bool, subject_override: str = None, body_override: str = None) -> dict:
        sent, skipped, failed = 0, 0, 0
        logger.info(f"Sending outreach to {len(leads)} leads (dry_run={dry_run})...")

        for lead in leads:
            if not lead.primary_contact_email:
                logger.warning(f"  Skipping {lead.company_name}: No valid email.")
                skipped += 1
                continue

            draft = (
                self.session.query(EmailDraft)
                .filter(EmailDraft.lead_id == lead.id)
                .filter(EmailDraft.email_type == "initial")
                .filter(EmailDraft.is_sent == False)
                .first()
            )

            if not draft:
                logger.warning(f"  No unsent initial draft for {lead.company_name}")
                skipped += 1
                continue

            # Apply manual overrides if provided
            if subject_override:
                draft.subject = subject_override
            if body_override:
                draft.body = body_override

            if dry_run:
                logger.info(f"  [DRY RUN] Would send to {lead.primary_contact_email}: {draft.subject}")
                sent += 1
                continue

            try:
                result = self.mailer.send_email(
                    to=lead.primary_contact_email,
                    subject=draft.subject,
                    body=draft.body,
                    sender_name=settings.sender_name,
                    sender_email=settings.sender_email,
                )

                # Mark draft as sent
                draft.is_sent = True
                draft.sent_at = datetime.utcnow()
                draft.gmail_message_id = result.get("id", "")

                # Log event
                event = OutreachEvent(
                    lead_id=lead.id,
                    channel=OutreachChannel.EMAIL,
                    event_type="sent",
                    notes=f"Initial email sent via SMTP. Subject: {draft.subject}",
                )
                self.session.add(event)

                # Update lead status
                lead.status = LeadStatus.EMAIL_SENT
                sent += 1
                logger.info(f"  ✓ Sent to {lead.primary_contact_email} ({lead.company_name})")

            except Exception as e:
                logger.error(f"  ✗ Failed sending to {lead.company_name}: {e}")
                failed += 1

        self.session.commit()

        summary = {"sent": sent, "skipped": skipped, "failed": failed, "dry_run": dry_run}
        logger.info(f"Outreach complete: {summary}")
        return summary
