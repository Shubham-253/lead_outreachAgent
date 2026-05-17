"""
FastAPI backend — REST API for the CRM Dashboard.
Provides endpoints for leads, pipeline stats, email previews, and agent triggers.
"""
from fastapi import FastAPI, HTTPException, Query, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
import json
import os

from sqlalchemy.orm import Session
from sqlalchemy import func

from models import Lead, LeadStatus, EmailDraft, OutreachEvent, LeadNote, init_db, get_engine
from config import settings

# ── App setup ──────────────────────────────────────────────────────────────

app = FastAPI(
    title="AI Sales Agent API",
    description="Backend API for the AI-powered B2B sales agent system",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Database
engine = init_db(settings.database_url)


def get_db():
    with Session(engine) as session:
        yield session


# ── Pydantic schemas ───────────────────────────────────────────────────────


class LeadOut(BaseModel):
    id: int
    company_name: str
    industry: Optional[str]
    region: Optional[str]
    pain_point: Optional[str]
    ai_solution: Optional[str]
    website: Optional[str]
    linkedin_url: Optional[str]
    company_size: Optional[str]
    primary_contact_name: Optional[str]
    primary_contact_title: Optional[str]
    primary_contact_email: Optional[str]
    primary_contact_email_verified: Optional[bool]
    primary_contact_linkedin: Optional[str]
    fit_score: Optional[float]
    priority: Optional[str]
    status: str
    recent_news: Optional[str]
    description: Optional[str]
    enriched_pain_point: Optional[str]
    buying_signals: Optional[str]
    research_sources: Optional[str]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class EmailDraftOut(BaseModel):
    id: int
    email_type: str
    subject: Optional[str]
    body: Optional[str]
    is_sent: bool
    sent_at: Optional[datetime]

    class Config:
        from_attributes = True


class OutreachEventOut(BaseModel):
    id: int
    channel: Optional[str]
    event_type: Optional[str]
    notes: Optional[str]
    reply_classification: Optional[str]
    occurred_at: Optional[datetime]

    class Config:
        from_attributes = True


class PipelineStats(BaseModel):
    total: int
    by_status: dict
    avg_fit_score: float
    top_industries: list
    emails_sent: int
    meetings_booked: int
    reply_rate: float


class AgentRunRequest(BaseModel):
    limit: int = 10
    dry_run: bool = True
    filepath: Optional[str] = None

class SendSelectedRequest(BaseModel):
    lead_ids: List[int]
    dry_run: bool = False
    subject_override: Optional[str] = None
    body_override: Optional[str] = None


# ── Endpoints ──────────────────────────────────────────────────────────────


@app.get("/api/health")
def health():
    return {"status": "ok", "company": settings.company_name}


@app.get("/api/stats", response_model=PipelineStats)
def get_stats(db: Session = Depends(get_db)):
    all_leads = db.query(Lead).all()
    total = len(all_leads)

    by_status = {}
    for lead in all_leads:
        by_status[lead.status] = by_status.get(lead.status, 0) + 1

    avg_score = sum(l.fit_score or 0 for l in all_leads) / max(total, 1)

    # Top industries
    industry_counts = {}
    for lead in all_leads:
        if lead.industry:
            industry_counts[lead.industry] = industry_counts.get(lead.industry, 0) + 1
    top_industries = sorted(industry_counts.items(), key=lambda x: -x[1])[:5]

    emails_sent = by_status.get("email_sent", 0) + by_status.get("followed_up", 0)
    meetings_booked = by_status.get("meeting_booked", 0)
    replied = by_status.get("replied", 0) + meetings_booked
    reply_rate = (replied / max(emails_sent, 1)) * 100

    return PipelineStats(
        total=total,
        by_status=by_status,
        avg_fit_score=round(avg_score, 1),
        top_industries=[{"industry": k, "count": v} for k, v in top_industries],
        emails_sent=emails_sent,
        meetings_booked=meetings_booked,
        reply_rate=round(reply_rate, 1),
    )


@app.get("/api/leads", response_model=List[LeadOut])
def list_leads(
    status: Optional[str] = None,
    industry: Optional[str] = None,
    priority: Optional[str] = None,
    min_score: Optional[float] = None,
    search: Optional[str] = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    db: Session = Depends(get_db),
):
    q = db.query(Lead)
    if status:
        q = q.filter(Lead.status == status)
    if industry:
        q = q.filter(Lead.industry.ilike(f"%{industry}%"))
    if priority:
        q = q.filter(Lead.priority == priority)
    if min_score is not None:
        q = q.filter(Lead.fit_score >= min_score)
    if search:
        q = q.filter(Lead.company_name.ilike(f"%{search}%"))
    return q.order_by(Lead.fit_score.desc()).offset(offset).limit(limit).all()


@app.get("/api/leads/{lead_id}", response_model=LeadOut)
def get_lead(lead_id: int, db: Session = Depends(get_db)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


@app.get("/api/leads/{lead_id}/emails", response_model=List[EmailDraftOut])
def get_lead_emails(lead_id: int, db: Session = Depends(get_db)):
    return db.query(EmailDraft).filter(EmailDraft.lead_id == lead_id).all()


@app.get("/api/leads/{lead_id}/events", response_model=List[OutreachEventOut])
def get_lead_events(lead_id: int, db: Session = Depends(get_db)):
    return (
        db.query(OutreachEvent)
        .filter(OutreachEvent.lead_id == lead_id)
        .order_by(OutreachEvent.occurred_at.desc())
        .all()
    )


@app.patch("/api/leads/{lead_id}/status")
def update_lead_status(lead_id: int, status: str, db: Session = Depends(get_db)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    lead.status = status
    db.commit()
    return {"ok": True, "status": status}


EDITABLE_CONTACT_FIELDS = {
    "primary_contact_name", "primary_contact_title",
    "primary_contact_email", "primary_contact_linkedin",
}

@app.patch("/api/leads/{lead_id}/contact")
def update_contact_field(lead_id: int, payload: dict, db: Session = Depends(get_db)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    updated = {}
    for field, value in payload.items():
        if field not in EDITABLE_CONTACT_FIELDS:
            raise HTTPException(status_code=400, detail=f"Field '{field}' is not editable")
        setattr(lead, field, value or None)
        updated[field] = value
    db.commit()
    return {"ok": True, "updated": updated}


# ── Agent trigger endpoints ─────────────────────────────────────────────────


@app.post("/api/agents/ingest")
def trigger_ingest(req: AgentRunRequest, db: Session = Depends(get_db)):
    if not req.filepath:
        raise HTTPException(status_code=400, detail="filepath required")
    from agents.ingestion_agent import IngestionAgent
    result = IngestionAgent(db).run(req.filepath)
    return result


@app.post("/api/agents/enrich")
def trigger_enrich(req: AgentRunRequest, db: Session = Depends(get_db)):
    from agents.enrichment_agent import EnrichmentAgent
    return EnrichmentAgent(db).run(limit=req.limit)


@app.post("/api/agents/score")
def trigger_score(req: AgentRunRequest, db: Session = Depends(get_db)):
    from agents.research_agent import ResearchAgent
    return ResearchAgent(db).run(limit=req.limit)


@app.post("/api/agents/draft")
def trigger_draft(req: AgentRunRequest, db: Session = Depends(get_db)):
    from agents.personalization_agent import PersonalizationAgent
    return PersonalizationAgent(db).run(limit=req.limit)


@app.post("/api/agents/send")
def trigger_send(req: AgentRunRequest, db: Session = Depends(get_db)):
    from agents.outreach_agent import OutreachAgent
    return OutreachAgent(db).run(limit=req.limit, dry_run=req.dry_run)


@app.post("/api/agents/send_selected")
def trigger_send_selected(req: SendSelectedRequest, db: Session = Depends(get_db)):
    from agents.outreach_agent import OutreachAgent
    return OutreachAgent(db).send_specific_leads(
        lead_ids=req.lead_ids, 
        dry_run=req.dry_run,
        subject_override=req.subject_override,
        body_override=req.body_override
    )


@app.post("/api/agents/followup")
def trigger_followup(req: AgentRunRequest, db: Session = Depends(get_db)):
    from agents.followup_agent import FollowUpAgent
    return FollowUpAgent(db).run(dry_run=req.dry_run)


@app.post("/api/agents/replies")
def trigger_replies(db: Session = Depends(get_db)):
    from agents.reply_handler import ReplyHandlerAgent
    return ReplyHandlerAgent(db).run()
