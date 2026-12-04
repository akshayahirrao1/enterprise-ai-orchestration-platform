"""
PII and Secret Detection & Redaction Utilities.

Masks credentials, API tokens, SSNs, Luhn-valid payment cards, emails, and phone numbers
before logs, external LLM calls, or end-user responses leave a trust boundary.
"""

import re

from pydantic import BaseModel, Field

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("api_secret", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}\b", re.IGNORECASE)),
)
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,16}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\w)")


class PIIFinding(BaseModel):
    entity_type: str
    replacement: str


class RedactionResult(BaseModel):
    redacted_text: str
    findings: list[PIIFinding] = Field(default_factory=list)
    redaction_count: int = 0


def _luhn_valid(number_str: str) -> bool:
    digits = [int(ch) for ch in number_str if ch.isdigit()]
    if not (13 <= len(digits) <= 16):
        return False
    checksum = 0
    reverse_digits = digits[::-1]
    for idx, d in enumerate(reverse_digits):
        if idx % 2 == 1:
            doubled = d * 2
            checksum += doubled - 9 if doubled > 9 else doubled
        else:
            checksum += d
    return checksum % 10 == 0


def detect_and_redact(
    text: str,
    *,
    redact_emails: bool = True,
    redact_phones: bool = True,
) -> RedactionResult:
    """Detect and mask secrets and PII entities deterministically."""
    if not text:
        return RedactionResult(redacted_text=text, findings=[], redaction_count=0)

    masked = text
    findings: list[PIIFinding] = []

    for entity_type, pattern in _SECRET_PATTERNS:
        matches = pattern.findall(masked)
        if matches:
            for _ in matches:
                findings.append(
                    PIIFinding(entity_type=entity_type, replacement="[REDACTED_SECRET]")
                )
            masked = pattern.sub("[REDACTED_SECRET]", masked)

    ssn_matches = _SSN_RE.findall(masked)
    if ssn_matches:
        for _ in ssn_matches:
            findings.append(PIIFinding(entity_type="ssn", replacement="[REDACTED_SSN]"))
        masked = _SSN_RE.sub("[REDACTED_SSN]", masked)

    def _replace_card(match: re.Match[str]) -> str:
        raw = match.group(0)
        if _luhn_valid(raw):
            findings.append(PIIFinding(entity_type="credit_card", replacement="[REDACTED_CARD]"))
            return "[REDACTED_CARD]"
        return raw

    masked = _CARD_RE.sub(_replace_card, masked)

    if redact_emails:
        email_matches = _EMAIL_RE.findall(masked)
        if email_matches:
            for _ in email_matches:
                findings.append(PIIFinding(entity_type="email", replacement="[REDACTED_EMAIL]"))
            masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", masked)

    if redact_phones:
        phone_matches = _PHONE_RE.findall(masked)
        if phone_matches:
            for _ in phone_matches:
                findings.append(PIIFinding(entity_type="phone", replacement="[REDACTED_PHONE]"))
            masked = _PHONE_RE.sub("[REDACTED_PHONE]", masked)

    return RedactionResult(
        redacted_text=masked,
        findings=findings,
        redaction_count=len(findings),
    )
