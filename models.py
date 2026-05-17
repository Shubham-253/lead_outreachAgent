"""
SQLAlchemy ORM models for the AI Sales Agent database.
"""
from sqlalchemy import (
    create_engine, Column, Integer, String, Text,
    Float, DateTime, Boolean, ForeignKey, Enum
)
from sqlalchemy.orm import DeclarativeBase, relationship, Session
from sqlalchemy.sql import func
import enum
from datetime import datetime


class Base(DeclarativeBase):
    pass


# ── Enums ──────────────────────────────────────────────────────────────────


class LeadStatus(str, enum.Enum):
    NEW = "new"
    ENRICHED = "enriched"
    SCORED = "scored"
    SKIPPED = "skipped"         # score too low
    EMAIL_DRAFTED = "email_drafted"
    EMAIL_SENT = "email_sent"
    FOLLOWED_UP = "followed_up"
    REPLIED = "replied"
    MEETING_BOOKED = "meeting_booked"
    CLOSED_WON = "closed_won"
    CLOSED_LOST = "closed_lost"
    UNSUBSCRIBED = "unsubscribed"


class OutreachChannel(str, enum.Enum):
    EMAIL = "email"
    LINKEDIN = "linkedin"
    PHONE = "phone"


class ReplyClassification(str, enum.Enum):
    INTERESTED = "interested"
    NOT_NOW = "not_now"
    REFERRAL = "referral"
    NOT_RELEVANT = "not_relevant"
    UNSUBSCRIBE = "unsubscribe"
    UNKNOWN = "unknown"


# ── Models ─────────────────────────────────────────────────────────────────


class Lead(Base):
    """Core lead record — one per company."""
    __tablename__ = "leads"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # From lead list
    company_name = Column(String(255), nullable=False, index=True)
    industry = Column(String(100))
    region = Column(String(100))
    pain_point = Column(Text)
    ai_solution = Column(Text)
    source_file = Column(String(255))          # which PDF/CSV it came from

    # Enrichment fields
    website = Column(String(500))
    linkedin_url = Column(String(500))
    company_size = Column(String(50))          # e.g. "500-1000 employees"
    funding_stage = Column(String(100))        # e.g. "Series B"
    tech_stack = Column(Text)                  # JSON string
    recent_news = Column(Text)                 # JSON string: list of headlines
    description = Column(Text)

    # Decision makers
    primary_contact_name = Column(String(200))
    primary_contact_title = Column(String(200))
    primary_contact_email = Column(String(200))
    primary_contact_email_verified = Column(Boolean, default=False)  # True = MX-validated
    primary_contact_linkedin = Column(String(500))   # personal LinkedIn profile URL

    # Live-enriched pain point (from news/about/CEO posts — richer than PDF)
    enriched_pain_point = Column(Text)
    buying_signals = Column(Text)       # JSON: [{signal, source, weight}]
    research_sources = Column(Text)     # JSON: list of URLs/snippets used

    # Scoring
    fit_score = Column(Float, default=0.0)     # 0–100
    fit_score_reason = Column(Text)
    priority = Column(String(20), default="medium")  # low / medium / high

    # Status
    status = Column(String(50), default=LeadStatus.NEW)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    # Relationships
    outreach_events = relationship("OutreachEvent", back_populates="lead", cascade="all, delete-orphan")
    emails = relationship("EmailDraft", back_populates="lead", cascade="all, delete-orphan")
    notes = relationship("LeadNote", back_populates="lead", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Lead {self.company_name} [{self.status}] score={self.fit_score}>"


class EmailDraft(Base):
    """Generated email drafts for a lead."""
    __tablename__ = "email_drafts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=False)

    subject = Column(String(500))
    body = Column(Text)
    email_type = Column(String(50))            # initial / followup_1 / followup_2
    is_sent = Column(Boolean, default=False)
    sent_at = Column(DateTime)
    gmail_message_id = Column(String(255))     # for tracking replies
    created_at = Column(DateTime, default=func.now())

    lead = relationship("Lead", back_populates="emails")


class OutreachEvent(Base):
    """Log of every outreach action taken."""
    __tablename__ = "outreach_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=False)

    channel = Column(String(50))               # email / linkedin / phone
    event_type = Column(String(100))           # sent / opened / replied / bounced / followup_sent
    notes = Column(Text)
    reply_text = Column(Text)
    reply_classification = Column(String(50))
    occurred_at = Column(DateTime, default=func.now())

    lead = relationship("Lead", back_populates="outreach_events")


class LeadNote(Base):
    """Free-form notes on a lead (manual or AI-generated)."""
    __tablename__ = "lead_notes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=False)
    content = Column(Text)
    author = Column(String(100), default="AI Agent")
    created_at = Column(DateTime, default=func.now())

    lead = relationship("Lead", back_populates="notes")


# ── DB bootstrap ───────────────────────────────────────────────────────────


def get_engine(database_url: str):
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    return create_engine(database_url, connect_args=connect_args, echo=False)


def init_db(database_url: str):
    engine = get_engine(database_url)
    Base.metadata.create_all(engine)
    return engine
