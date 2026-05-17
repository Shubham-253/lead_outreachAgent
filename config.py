"""
Central configuration — loaded from .env file.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from typing import List
import os


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── LLM ──────────────────────────────────────
    google_api_key: str = Field(default="", description="Google Gemini API key")
    openai_api_key: str = Field(default="", description="OpenAI API key")

    # ── Search & enrichment ───────────────────────
    tavily_api_key: str = Field(default="", description="Tavily search API key")

    # ── Email (SMTP & IMAP) ─────────────────────────────
    smtp_server: str = "smtp.hostinger.com"
    smtp_port: int = 465
    imap_server: str = "imap.hostinger.com"
    imap_port: int = 993
    smtp_username: str = ""
    smtp_password: str = ""
    sender_email: str = "shubham.pandey@venaai.com"
    sender_name: str = "Shubham Pandey"

    # ── Your company profile ──────────────────────
    company_name: str = "YourAI Co"
    company_tagline: str = "We build custom AI solutions for enterprise teams"
    company_services: str = "AI automation,Custom ML models,RAG/chatbot systems,Computer vision,Predictive analytics,AI consulting"
    company_website: str = "https://yourcompany.com"
    company_calendly_url: str = "https://calendly.com/yourname/30min"

    # ── Database ──────────────────────────────────
    database_url: str = "sqlite:///./data/leads.db"

    # ── App ───────────────────────────────────────
    app_port: int = 8000
    log_level: str = "INFO"

    @property
    def services_list(self) -> List[str]:
        return [s.strip() for s in self.company_services.split(",")]


settings = Settings()
