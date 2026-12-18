"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _resolve_path(raw_path: str) -> Path:
    path = Path(raw_path)
    return path if path.is_absolute() else (BASE_DIR / path)


@dataclass
class Settings:
    """Runtime settings for ClaimDost."""

    llm_provider: str = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
    google_api_key: str = os.getenv("GOOGLE_API_KEY", "").strip()
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    groq_api_key: str = os.getenv("GROQ_API_KEY", "").strip()
    groq_model: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "").strip()
    claude_model: str = os.getenv("CLAUDE_MODEL", "claude-3-5-haiku-latest").strip()

    high_value_threshold_inr: int = int(os.getenv("HIGH_VALUE_THRESHOLD_INR", "25000"))
    low_ocr_confidence_threshold: float = float(
        os.getenv("LOW_OCR_CONFIDENCE_THRESHOLD", "0.75")
    )

    db_path: Path = _resolve_path(os.getenv("DB_PATH", "data/claimdost.db"))
    checkpoint_db_path: Path = _resolve_path(
        os.getenv("CHECKPOINT_DB_PATH", "data/checkpoints.db")
    )
    chroma_path: Path = _resolve_path(os.getenv("CHROMA_PATH", "data/chroma_db"))
    policies_dir: Path = BASE_DIR / "data" / "policies"
    sample_claims_dir: Path = BASE_DIR / "data" / "sample_claims"

    api_url: str = os.getenv("API_URL", "http://127.0.0.1:8000").strip()


def get_settings() -> Settings:
    """Return fresh settings reflecting current environment variables."""
    return Settings(
        llm_provider=os.getenv("LLM_PROVIDER", "gemini").strip().lower(),
        google_api_key=os.getenv("GOOGLE_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        groq_model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip(),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(),
        claude_model=os.getenv("CLAUDE_MODEL", "claude-3-5-haiku-latest").strip(),
        high_value_threshold_inr=int(os.getenv("HIGH_VALUE_THRESHOLD_INR", "25000")),
        low_ocr_confidence_threshold=float(
            os.getenv("LOW_OCR_CONFIDENCE_THRESHOLD", "0.75")
        ),
        db_path=_resolve_path(os.getenv("DB_PATH", "data/claimdost.db")),
        checkpoint_db_path=_resolve_path(
            os.getenv("CHECKPOINT_DB_PATH", "data/checkpoints.db")
        ),
        chroma_path=_resolve_path(os.getenv("CHROMA_PATH", "data/chroma_db")),
        api_url=os.getenv("API_URL", "http://127.0.0.1:8000").strip(),
    )
