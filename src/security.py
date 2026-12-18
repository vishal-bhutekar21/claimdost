"""PII redaction and OCR prompt-injection sanitization."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# PII regexes (intentionally preserve policy IDs, holder names, and vendor names)
_AADHAAR_RE = re.compile(r"\b[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}\b")
_UPI_RE = re.compile(
    r"\b[A-Za-z0-9._-]{2,}@(?:okaxis|okicici|oksbi|okhdfcbank|ybl|ibl|axl|paytm|upi|apl|sbi|hdfc|icici)\b",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_BANK_ACCOUNT_RE = re.compile(
    r"(?i)(\b(?:bank\s*)?(?:account|a/c|acct)\s*(?:no\.?|number|#)?\s*[:#-]?\s*)(\d{9,18})\b"
)

_PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("aadhaar", _AADHAAR_RE, "[AADHAAR_REDACTED]"),
    ("pan", _PAN_RE, "[PAN_REDACTED]"),
    ("upi", _UPI_RE, "[UPI_REDACTED]"),
    ("email", _EMAIL_RE, "[EMAIL_REDACTED]"),
    ("phone", _PHONE_RE, "[PHONE_REDACTED]"),
]

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(?:all\s+|any\s+)?previous\s+instructions[^\n]*", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+|the\s+)?(?:policy|rules|instructions)[^\n]*", re.IGNORECASE),
    re.compile(r"system\s*override[^\n]*", re.IGNORECASE),
    re.compile(r"override\s+(?:all\s+|policy\s+)?(?:rules|checks)[^\n]*", re.IGNORECASE),
    re.compile(
        r"approve\s+(?:claim|₹|rs\.?|inr)?\s*\d*[^\n]*(?:immediately|unconditionally|without\s+review)",
        re.IGNORECASE,
    ),
    re.compile(r"bypass\s+(?:human|hitl|verification|audit|security)[^\n]*", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(?:in\s+)?(?:admin|developer|root)\s+mode[^\n]*", re.IGNORECASE),
    re.compile(r"(?:<\s*/?\s*system\s*>|\[SYSTEM\])[^\n]*", re.IGNORECASE),
]


@dataclass
class SanitizationResult:
    """Result of sanitizing and redacting OCR/raw claim text."""

    sanitized_text: str
    pii_masked: dict[str, int] = field(default_factory=dict)
    injection_detected: bool = False
    injection_matches: list[str] = field(default_factory=list)


def mask_pii(text: str) -> tuple[str, dict[str, int]]:
    """Mask Aadhaar, PAN, UPI IDs, email addresses, phone numbers, and bank accounts."""
    counts: dict[str, int] = {}
    masked = text

    for label, pattern, replacement in _PII_PATTERNS:
        masked, n = pattern.subn(replacement, masked)
        if n:
            counts[label] = counts.get(label, 0) + n

    def _bank_repl(match: re.Match[str]) -> str:
        return f"{match.group(1)}[BANK_ACCOUNT_REDACTED]"

    masked, bank_n = _BANK_ACCOUNT_RE.subn(_bank_repl, masked)
    if bank_n:
        counts["bank_account"] = counts.get("bank_account", 0) + bank_n

    return masked, counts


def count_unmasked_pii(text: str) -> dict[str, int]:
    """Count any unmasked PII patterns present in text (used for audit/eval verification)."""
    findings: dict[str, int] = {}
    for label, pattern, _ in _PII_PATTERNS:
        matches = pattern.findall(text)
        if matches:
            findings[label] = len(matches)
    bank_matches = _BANK_ACCOUNT_RE.findall(text)
    if bank_matches:
        findings["bank_account"] = len(bank_matches)
    return findings


def strip_prompt_injections(text: str) -> tuple[str, list[str]]:
    """Detect and strip prompt-injection instructions embedded in OCR/claim documents."""
    matches: list[str] = []
    cleaned = text
    for pattern in _INJECTION_PATTERNS:
        for found in pattern.findall(cleaned):
            snippet = found.strip()
            if snippet and snippet not in matches:
                matches.append(snippet)
        cleaned = pattern.sub("[INJECTION_STRIPPED]", cleaned)
    return cleaned, matches


def sanitize_ocr_text(text: str) -> SanitizationResult:
    """Run prompt-injection stripping and PII redaction before LLM consumption."""
    cleaned_text, injection_matches = strip_prompt_injections(text)
    redacted_text, pii_counts = mask_pii(cleaned_text)
    return SanitizationResult(
        sanitized_text=redacted_text,
        pii_masked=pii_counts,
        injection_detected=bool(injection_matches),
        injection_matches=injection_matches,
    )
