"""
Lead Ingestion Agent — parses lead files and saves them to the database.
"""
import logging
from pathlib import Path
from typing import List, Optional

from sqlalchemy.orm import Session

from models import Lead, LeadStatus, init_db, get_engine
from tools.pdf_parser import parse_lead_file
from config import settings

logger = logging.getLogger(__name__)


class IngestionAgent:
    """
    Reads a lead file (PDF, CSV, XLSX) and saves all companies
    as Lead records in the database, deduplicating by company name.
    """

    def __init__(self, db_session: Session):
        self.session = db_session

    def run(self, filepath: str) -> dict:
        """
        Parse the file at `filepath` and upsert leads into DB.
        Returns summary dict.
        """
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"Lead file not found: {filepath}")

        logger.info(f"Ingesting leads from: {path.name}")
        raw_leads = parse_lead_file(str(path))
        logger.info(f"  Parsed {len(raw_leads)} raw records")

        inserted, skipped, updated = 0, 0, 0

        for raw in raw_leads:
            company_name = (raw.get("company_name") or "").strip()
            if not company_name:
                skipped += 1
                continue

            # Check for existing lead
            existing = (
                self.session.query(Lead)
                .filter(Lead.company_name.ilike(company_name))
                .first()
            )

            if existing:
                # Update enrichable fields only if missing
                _update_if_empty(existing, raw, [
                    "industry", "region", "pain_point", "ai_solution",
                    "website", "company_size", "primary_contact_name",
                    "primary_contact_title", "primary_contact_email",
                    "primary_contact_linkedin",
                ])
                updated += 1
            else:
                lead = Lead(
                    company_name=company_name,
                    industry=raw.get("industry", ""),
                    region=raw.get("region", ""),
                    pain_point=raw.get("pain_point", ""),
                    ai_solution=raw.get("ai_solution", ""),
                    website=raw.get("website", ""),
                    company_size=raw.get("company_size", ""),
                    primary_contact_name=raw.get("primary_contact_name", ""),
                    primary_contact_title=raw.get("primary_contact_title", ""),
                    primary_contact_email=raw.get("primary_contact_email", ""),
                    primary_contact_linkedin=raw.get("primary_contact_linkedin", ""),
                    source_file=str(path.name),
                    status=LeadStatus.NEW,
                )
                self.session.add(lead)
                inserted += 1

        self.session.commit()

        summary = {
            "file": path.name,
            "total_parsed": len(raw_leads),
            "inserted": inserted,
            "updated": updated,
            "skipped": skipped,
        }
        logger.info(f"  Ingestion complete: {summary}")
        return summary


def _update_if_empty(lead: Lead, data: dict, fields: List[str]):
    for f in fields:
        if not getattr(lead, f, None) and data.get(f):
            setattr(lead, f, data[f])
