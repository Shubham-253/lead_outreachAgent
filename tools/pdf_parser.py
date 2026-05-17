"""
PDF Parser Tool — extracts structured lead data from PDF lead lists.
Handles both table-based and text-based PDF layouts.
Specifically handles the AI Services Outreach List format:
  Company | Region | Exact Pain Point ("Hook") | AI Solution to Offer
across multiple pages with section headers interleaved.
"""
import re
import json
from pathlib import Path
from typing import List, Dict, Any, Optional

import pdfplumber


# ── Field normalisation maps ───────────────────────────────────────────────

COLUMN_ALIASES = {
    # Company
    "company": "company_name",
    "company name": "company_name",
    "organization": "company_name",
    "org": "company_name",

    # Industry
    "industry": "industry",
    "sector": "industry",
    "vertical": "industry",

    # Region / Location
    "region": "region",
    "location": "region",
    "country": "region",
    "geography": "region",
    "hq": "region",

    # Size
    "size": "company_size",
    "employees": "company_size",
    "headcount": "company_size",
    "company size": "company_size",

    # Pain point
    "pain point": "pain_point",
    "pain points": "pain_point",
    "challenge": "pain_point",
    "challenges": "pain_point",
    "problem": "pain_point",
    "key challenge": "pain_point",

    # AI opportunity
    "ai solution": "ai_solution",
    "ai opportunity": "ai_solution",
    "opportunity": "ai_solution",
    "use case": "ai_solution",
    "ai use case": "ai_solution",
    "recommended ai solution": "ai_solution",
    "ai recommendation": "ai_solution",

    # Website
    "website": "website",
    "url": "website",
    "web": "website",

    # Contact
    "contact": "primary_contact_name",
    "contact name": "primary_contact_name",
    "decision maker": "primary_contact_name",
    "key contact": "primary_contact_name",
    "email": "primary_contact_email",
    "contact email": "primary_contact_email",
    "title": "primary_contact_title",
    "contact title": "primary_contact_title",
    "role": "primary_contact_title",
    "linkedin": "primary_contact_linkedin",
}


def _normalise_header(raw: str) -> str:
    """Lowercase + strip → canonical field name."""
    cleaned = raw.strip().lower().replace("\n", " ").replace("  ", " ")
    return COLUMN_ALIASES.get(cleaned, cleaned)


def _clean_cell(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip().replace("\n", " ")


class PDFLeadParser:
    """Extracts leads from a structured PDF (table or text list)."""

    def __init__(self, source_file: str):
        self.source_file = source_file
        self.path = Path(source_file)

    # ── Public API ──────────────────────────────────────────────────────

    def parse(self) -> List[Dict[str, Any]]:
        """Return list of raw lead dicts extracted from the PDF."""
        all_rows: List[List] = []

        with pdfplumber.open(self.path) as pdf:
            for page in pdf.pages:
                tables = page.extract_tables()
                if tables:
                    for table in tables:
                        all_rows.extend(table)
                else:
                    # Text-only page: convert text to synthetic row-per-line
                    text = page.extract_text() or ""
                    for line in text.split("\n"):
                        if line.strip():
                            all_rows.append([line.strip(), None, None, None])

        leads = self._parse_rows(all_rows)

        # Deduplicate by company name
        seen = set()
        unique = []
        for lead in leads:
            key = lead.get("company_name", "").lower().strip()
            if key and key not in seen:
                seen.add(key)
                lead["source_file"] = str(self.path.name)
                unique.append(lead)

        return unique

    # ── Row-level parsing ────────────────────────────────────────────────

    def _parse_rows(self, rows: List[List]) -> List[Dict[str, Any]]:
        """
        Walk all rows across all pages.
        - Detect column header rows (Company / Region / Pain Point / AI Solution)
        - Detect section headers (e.g. "1. Logistics & Supply Chain")
        - Accumulate data rows as leads
        """
        leads: List[Dict[str, Any]] = []
        current_industry = ""
        col_map: Dict[int, str] = {}   # col_index -> field_name
        has_headers = False

        # Patterns for section headings like "1. Logistics & Supply Chain (Global)"
        SECTION_PATTERN = re.compile(
            r'^\s*\d+\.\s*(Logistics|Healthcare|Legal|Manufacturing|Tech|SaaS|Finance|'
            r'Retail|E-commerce|Supply|HR|Education|Real Estate|Insurance|Media|Travel|Energy)',
            re.IGNORECASE
        )

        for row in rows:
            if not row or not any(row):
                continue

            cells = [_clean_cell(c) for c in row]
            non_empty = [c for c in cells if c.strip()]

            # ── Section header? ─────────────────────────────────────────
            if len(non_empty) <= 2 and cells[0] and SECTION_PATTERN.match(cells[0]):
                m = re.match(r'^\s*\d+\.\s*(.+?)(?:\s*\(|$)', cells[0])
                if m:
                    current_industry = m.group(1).strip()
                has_headers = False  # reset; new header will come
                continue

            # Skip preamble (single large merged cell)
            if len(non_empty) == 1 and len(cells[0]) > 80:
                continue

            # ── Column header row? ──────────────────────────────────────
            joined = " ".join(c.lower() for c in cells if c)
            if any(kw in joined for kw in ["pain point", "hook", "ai solution", "solution to offer"]):
                col_map = {}
                for i, cell in enumerate(cells):
                    cl = cell.lower()
                    if "pain" in cl or "hook" in cl or "challenge" in cl:
                        col_map[i] = "pain_point"
                    elif "ai solution" in cl or "solution to offer" in cl or "offer" in cl:
                        col_map[i] = "ai_solution"
                    elif "company" in cl:
                        col_map[i] = "company_name"
                    elif "region" in cl or "location" in cl or "country" in cl:
                        col_map[i] = "region"
                has_headers = True
                continue

            # ── Data row ────────────────────────────────────────────────
            if not has_headers:
                # Heuristic fallback: 3-4 cols, first looks like company name
                if 3 <= len(cells) <= 5 and cells[0] and len(cells[0]) < 60:
                    leads.append({
                        "company_name": cells[0],
                        "region": cells[1] if len(cells) > 1 else "",
                        "pain_point": cells[2] if len(cells) > 2 else "",
                        "ai_solution": cells[3] if len(cells) > 3 else "",
                        "industry": current_industry,
                    })
                continue

            record: Dict[str, Any] = {"industry": current_industry}
            for i, cell in enumerate(cells):
                field = col_map.get(i)
                if field and cell:
                    record[field] = cell

            name = record.get("company_name", "").strip()
            if not name or len(name) > 80 or name.lower() in {"company", ""}:
                continue

            leads.append(record)

        return leads

    # ── Text-block parsing (fallback) ────────────────────────────────────

    def _parse_text_block(self, text: str) -> List[Dict[str, Any]]:
        """Heuristic parser for bullet-list / numbered lead lists."""
        leads = []
        entries = re.split(r"\n\s*\d+[\.\)]\s+", text)

        for entry in entries:
            lines = [l.strip() for l in entry.split("\n") if l.strip()]
            if not lines:
                continue

            record: Dict[str, Any] = {}
            record["company_name"] = lines[0]

            for line in lines[1:]:
                if ":" in line:
                    key, _, val = line.partition(":")
                    norm_key = _normalise_header(key)
                    if norm_key:
                        record[norm_key] = val.strip()
                elif re.search(r"(pain|challenge|problem)", line, re.I):
                    record.setdefault("pain_point", line)
                elif re.search(r"(ai|ml|machine learning|automation)", line, re.I):
                    record.setdefault("ai_solution", line)

            if record.get("company_name"):
                leads.append(record)

        return leads


# ── Convenience function ───────────────────────────────────────────────────


def parse_lead_file(filepath: str) -> List[Dict[str, Any]]:
    """Parse any supported lead file format (PDF, CSV, XLSX)."""
    path = Path(filepath)
    ext = path.suffix.lower()

    if ext == ".pdf":
        return PDFLeadParser(filepath).parse()

    elif ext == ".csv":
        import pandas as pd
        df = pd.read_csv(filepath)
        df.columns = [_normalise_header(c) for c in df.columns]
        df = df.where(df.notna(), other="")
        return df.to_dict(orient="records")

    elif ext in (".xlsx", ".xls"):
        import pandas as pd
        df = pd.read_excel(filepath)
        df.columns = [_normalise_header(c) for c in df.columns]
        df = df.where(df.notna(), other="")
        return df.to_dict(orient="records")

    else:
        raise ValueError(f"Unsupported file format: {ext}")
