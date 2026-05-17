# 🤖 AI Sales Agent System

An autonomous AI-powered B2B sales team that ingests company lead lists and performs the full sales cycle — enrichment, scoring, personalized outreach, follow-ups, and reply handling.

## Architecture

```
Lead File (PDF/CSV)
     ↓
📥 Ingestion Agent      → Parses companies into the database
     ↓
🔍 Enrichment Agent     → Website scraping, news, decision makers
     ↓
🧠 Research Agent       → Gemini scores each lead 0-100
     ↓
✍️  Personalization Agent → Drafts 3 personalized emails per lead
     ↓
📧 Outreach Agent       → Sends via Gmail API
     ↓
🔄 Follow-up Agent      → Day 4 + Day 9 follow-up sequences
     ↓
💬 Reply Handler        → Classifies replies, auto-responds, books meetings
     ↓
📊 CRM Dashboard        → Full web UI with pipeline kanban
```

## Setup

### 1. Install dependencies
```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Configure environment
```bash
cp .env.example .env
# Edit .env with your API keys
```

Required keys:
- `GOOGLE_API_KEY` — [Google AI Studio](https://aistudio.google.com)
- `TAVILY_API_KEY` — [Tavily](https://tavily.com) (free tier available)
- Gmail OAuth: download `credentials.json` from [Google Cloud Console](https://console.cloud.google.com)

### 3. Set your company profile in `.env`
```env
COMPANY_NAME=Your AI Co
COMPANY_SERVICES=AI automation,Custom ML models,RAG chatbots
COMPANY_WEBSITE=https://yourcompany.com
COMPANY_CALENDLY_URL=https://calendly.com/you/30min
SENDER_EMAIL=you@yourdomain.com
SENDER_NAME=Your Name
```

## CLI Usage

```bash
# Full pipeline (safe dry-run by default)
python main.py run-all data/raw_lists/leads.pdf

# Step by step
python main.py ingest data/raw_lists/leads.pdf
python main.py enrich --limit 20
python main.py score
python main.py draft
python main.py preview          # Review emails before sending
python main.py send --dry-run   # Test without sending
python main.py send             # Actually send
python main.py followup
python main.py replies

# Check status
python main.py status
```

## Start the Dashboard

### Terminal 1 — API server
```bash
uvicorn api:app --reload --port 8000
```

### Terminal 2 — Dashboard (static file server)
```bash
cd dashboard && python -m http.server 3000
```

Open: **http://localhost:3000**

## Project Structure

```
lead_gen_agent/
├── agents/
│   ├── ingestion_agent.py      # PDF/CSV → database
│   ├── enrichment_agent.py     # Web scraping + news
│   ├── research_agent.py       # Gemini fit scoring
│   ├── personalization_agent.py # Email generation
│   ├── outreach_agent.py       # Gmail sending
│   ├── followup_agent.py       # Follow-up sequences
│   └── reply_handler.py        # Reply classification
├── tools/
│   ├── pdf_parser.py           # PDF/CSV/XLSX parser
│   ├── web_scraper.py          # Playwright + BeautifulSoup
│   └── email_sender.py         # Gmail API client
├── dashboard/
│   ├── index.html              # CRM web UI
│   ├── dashboard.css           # Styles
│   └── dashboard.js            # Frontend logic
├── data/
│   └── raw_lists/              # Drop lead files here
├── api.py                      # FastAPI backend
├── main.py                     # CLI orchestrator
├── models.py                   # SQLAlchemy ORM
├── config.py                   # Settings (from .env)
└── requirements.txt
```

## Supported Lead File Formats
- **PDF** — tables or structured text lists
- **CSV** — any column layout (auto-detected)
- **XLSX/XLS** — Excel files

Column headers are auto-normalised (e.g. "Pain Points", "pain_point", "challenge" all map correctly).
