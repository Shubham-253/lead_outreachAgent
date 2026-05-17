"""
main.py — CLI Orchestrator for the AI Sales Agent System.

Usage:
    python main.py ingest data/raw_lists/leads.pdf
    python main.py enrich
    python main.py score
    python main.py draft
    python main.py preview
    python main.py send --dry-run
    python main.py send
    python main.py followup
    python main.py replies
    python main.py run-all data/raw_lists/leads.pdf  ← full pipeline
    python main.py status
"""
import logging
import os
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.progress import track

from config import settings
from models import Lead, LeadStatus, EmailDraft, init_db, get_engine
from sqlalchemy.orm import Session

# ── Setup ──────────────────────────────────────────────────────────────────

app = typer.Typer(
    name="sales-agent",
    help="🤖 AI Sales Agent — autonomous B2B outreach system",
    add_completion=False,
)
console = Console()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

# Ensure data directory exists
Path("data").mkdir(exist_ok=True)


def get_session() -> Session:
    engine = init_db(settings.database_url)
    return Session(engine)


# ── Commands ───────────────────────────────────────────────────────────────


@app.command()
def ingest(filepath: str = typer.Argument(..., help="Path to PDF, CSV, or XLSX lead file")):
    """📥 Parse a lead file and save companies to the database."""
    from agents.ingestion_agent import IngestionAgent
    with get_session() as session:
        agent = IngestionAgent(session)
        result = agent.run(filepath)
    console.print(Panel(
        f"[green]✓[/green] Ingested from [bold]{result['file']}[/bold]\n"
        f"  Inserted: {result['inserted']}  |  Updated: {result['updated']}  |  Skipped: {result['skipped']}",
        title="📥 Ingestion Complete",
    ))


@app.command()
def enrich(limit: int = typer.Option(20, help="Max leads to enrich"), force: bool = False):
    """🔍 Enrich leads with website data, news, and decision makers."""
    from agents.enrichment_agent import EnrichmentAgent
    with get_session() as session:
        agent = EnrichmentAgent(session)
        with console.status("Enriching leads..."):
            result = agent.run(limit=limit, force=force)
    console.print(f"[green]✓[/green] Enriched: {result['enriched']}  Failed: {result['failed']}")


@app.command()
def score(limit: int = typer.Option(100, help="Max leads to score")):
    """🧠 Score leads by fit with your AI services (0-100)."""
    from agents.research_agent import ResearchAgent
    with get_session() as session:
        agent = ResearchAgent(session)
        with console.status("Scoring leads with Gemini..."):
            result = agent.run(limit=limit)
    console.print(f"[green]✓[/green] Scored: {result['scored']}  Failed: {result['failed']}")


@app.command()
def draft(limit: int = typer.Option(20, help="Max leads to draft emails for")):
    """✍️ Generate personalized emails for scored leads."""
    from agents.personalization_agent import PersonalizationAgent
    with get_session() as session:
        agent = PersonalizationAgent(session)
        with console.status("Drafting personalized emails..."):
            result = agent.run(limit=limit)
    console.print(f"[green]✓[/green] Drafted: {result['drafted']}  Failed: {result['failed']}")


@app.command()
def preview(limit: int = typer.Option(3, help="Number of leads to preview")):
    """👁️ Preview drafted emails before sending."""
    from agents.outreach_agent import OutreachAgent
    with get_session() as session:
        agent = OutreachAgent(session)
        previews = agent.preview_emails(limit=limit)

    for p in previews:
        console.print(Panel(
            f"[bold]{p['lead']}[/bold]\n"
            f"Contact: {p['contact']} | Score: {p['score']:.0f}/100\n\n"
            + "\n\n".join(
                f"[yellow]--- {e['type'].upper()} ---[/yellow]\n"
                f"Subject: {e['subject']}\n\n{e['body'][:600]}..."
                for e in p["emails"]
            ),
            title="📧 Email Preview",
        ))


@app.command()
def send(
    limit: int = typer.Option(10, help="Max emails to send"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview without sending"),
):
    """📧 Send initial outreach emails (use --dry-run to preview)."""
    from agents.outreach_agent import OutreachAgent
    with get_session() as session:
        agent = OutreachAgent(session)
        result = agent.run(limit=limit, dry_run=dry_run)
    label = "[yellow][DRY RUN][/yellow] " if dry_run else ""
    console.print(f"{label}[green]✓[/green] Sent: {result['sent']}  Skipped: {result['skipped']}  Failed: {result['failed']}")


@app.command()
def followup(dry_run: bool = typer.Option(False, "--dry-run")):
    """🔄 Send follow-up emails to leads due for follow-up."""
    from agents.followup_agent import FollowUpAgent
    with get_session() as session:
        agent = FollowUpAgent(session)
        result = agent.run(dry_run=dry_run)
    console.print(f"[green]✓[/green] FU1 sent: {result['fu1_sent']}  FU2 sent: {result['fu2_sent']}")


@app.command()
def replies(max_emails: int = typer.Option(20, help="Max inbox emails to process")):
    """💬 Read inbox replies, classify, and auto-respond."""
    from agents.reply_handler import ReplyHandlerAgent
    with get_session() as session:
        agent = ReplyHandlerAgent(session)
        with console.status("Processing replies..."):
            result = agent.run(max_emails=max_emails)
    console.print(f"[green]✓[/green] Classified: {result['classified']}  Auto-responded: {result['responded']}")


@app.command()
def run_all(
    filepath: str = typer.Argument(..., help="Lead file to process"),
    limit: int = typer.Option(10, help="Max leads to process end-to-end"),
    dry_run: bool = typer.Option(True, help="Dry run for sending (default: True for safety)"),
):
    """🚀 Run the full pipeline: ingest → enrich → score → draft → send."""
    console.rule("[bold blue]🤖 AI Sales Agent — Full Pipeline")

    steps = [
        ("📥 Ingesting leads", lambda: _run_ingest(filepath)),
        ("🔍 Enriching leads", lambda: _run_enrich(limit)),
        ("🧠 Scoring leads", lambda: _run_score(limit)),
        ("✍️  Drafting emails", lambda: _run_draft(limit)),
        ("📧 Sending emails", lambda: _run_send(limit, dry_run)),
    ]

    for label, fn in steps:
        with console.status(f"{label}..."):
            try:
                fn()
                console.print(f"[green]✓[/green] {label} — done")
            except Exception as e:
                console.print(f"[red]✗[/red] {label} — failed: {e}")

    status_cmd()


@app.command("status")
def status_cmd():
    """📊 Show pipeline status overview."""
    with get_session() as session:
        _print_status(session)


# ── Pipeline helpers ───────────────────────────────────────────────────────


def _run_ingest(filepath):
    from agents.ingestion_agent import IngestionAgent
    with get_session() as s:
        IngestionAgent(s).run(filepath)


def _run_enrich(limit):
    from agents.enrichment_agent import EnrichmentAgent
    with get_session() as s:
        EnrichmentAgent(s).run(limit=limit)


def _run_score(limit):
    from agents.research_agent import ResearchAgent
    with get_session() as s:
        ResearchAgent(s).run(limit=limit)


def _run_draft(limit):
    from agents.personalization_agent import PersonalizationAgent
    with get_session() as s:
        PersonalizationAgent(s).run(limit=limit)


def _run_send(limit, dry_run):
    from agents.outreach_agent import OutreachAgent
    with get_session() as s:
        OutreachAgent(s).run(limit=limit, dry_run=dry_run)


# ── Status table ───────────────────────────────────────────────────────────


def _print_status(session: Session):
    all_leads = session.query(Lead).all()
    total = len(all_leads)

    # Count by status
    status_counts = {}
    for lead in all_leads:
        status_counts[lead.status] = status_counts.get(lead.status, 0) + 1

    # Top leads
    top_leads = (
        session.query(Lead)
        .filter(Lead.fit_score > 0)
        .order_by(Lead.fit_score.desc())
        .limit(10)
        .all()
    )

    # Pipeline table
    table = Table(title=f"📊 Pipeline Status ({total} total leads)")
    table.add_column("Status", style="cyan")
    table.add_column("Count", justify="right", style="bold white")

    order = [s.value for s in LeadStatus]
    for status in order:
        count = status_counts.get(status, 0)
        if count > 0:
            icon = {
                "new": "⬜", "enriched": "🔵", "scored": "🟡", "skipped": "⚫",
                "email_drafted": "✏️", "email_sent": "📤", "followed_up": "🔄",
                "replied": "💬", "meeting_booked": "📅", "closed_won": "🏆",
                "closed_lost": "❌", "unsubscribed": "🚫",
            }.get(status, "")
            table.add_row(f"{icon} {status}", str(count))

    console.print(table)

    if top_leads:
        top_table = Table(title="🏆 Top Scored Leads")
        top_table.add_column("Company", style="bold")
        top_table.add_column("Industry")
        top_table.add_column("Score", justify="right", style="green")
        top_table.add_column("Priority")
        top_table.add_column("Status")

        for lead in top_leads:
            top_table.add_row(
                lead.company_name,
                lead.industry or "—",
                f"{lead.fit_score:.0f}",
                lead.priority or "—",
                lead.status,
            )
        console.print(top_table)


# ── Entry point ────────────────────────────────────────────────────────────


if __name__ == "__main__":
    app()
