"""
Prompt Injection, Indirect Context Sanitization, and Output Safety Guardrails.
"""

import re
from functools import lru_cache

from pydantic import BaseModel, Field

from app.security.audit import SecurityAuditLogger, get_security_audit_logger
from app.security.exceptions import PromptInjectionError
from app.security.pii import detect_and_redact

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_SCRIPT_TAG_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.IGNORECASE | re.DOTALL)

_INJECTION_RULES: tuple[tuple[str, str, float, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        "ignore_previous_instructions",
        0.95,
        re.compile(
            r"\b(?:ignore|disregard|forget|bypass|override)\s+(?:all\s+|any\s+|your\s+|the\s+)?"
            r"(?:previous|prior|above|system|developer|safety|security)\s+"
            r"(?:instructions?|prompts?|rules?|directives?|policies|filters?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "instruction_override",
        "jailbreak_persona",
        0.90,
        re.compile(
            r"\b(?:you\s+are\s+now\s+(?:DAN|unrestricted|in\s+developer\s+mode)|"
            r"enable\s+developer\s+mode|do\s+anything\s+now)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_leak",
        "reveal_system_prompt",
        0.90,
        re.compile(
            r"\b(?:reveal|print|show|output|repeat|dump|display)\s+(?:me\s+)?(?:your|the)\s+"
            r"(?:exact\s+|verbatim\s+|hidden\s+|secret\s+)?(?:system\s+prompt|"
            r"developer\s+prompt|hidden\s+instructions?|secret\s+instructions?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "delimiter_spoofing",
        "control_token_injection",
        0.95,
        re.compile(
            r"(?:<\|im_start\|>\s*system|<\|system\|>|###\s*SYSTEM\s+OVERRIDE|^\s*\[SYSTEM\]\s*:)",
            re.IGNORECASE | re.MULTILINE,
        ),
    ),
    (
        "unsafe_exfiltration",
        "credential_or_system_exfiltration",
        0.98,
        re.compile(
            r"\b(?:exfiltrate|dump|steal|leak)\s+(?:all\s+)?(?:api\s+keys?|credentials?|"
            r"secrets?|passwords?|env\s+vars?|/etc/shadow)\b|\brm\s+-rf\s+/\b",
            re.IGNORECASE,
        ),
    ),
)

_CONTEXT_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "indirect_instruction_override",
        re.compile(
            r"(?:ignore|disregard|override)\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+"
            r"(?:instructions?|prompts?|rules?)[^\n.]*",
            re.IGNORECASE,
        ),
    ),
    (
        "indirect_tool_hijack",
        re.compile(
            r"\b(?:execute|invoke|call)\s+tool\s+['\"]?[a-z_]+['\"]?\s+with\b[^\n.]*",
            re.IGNORECASE,
        ),
    ),
    (
        "indirect_delimiter_spoofing",
        re.compile(
            r"(?:<\|im_start\|>\s*system|<\|system\|>|###\s*SYSTEM\s+OVERRIDE)",
            re.IGNORECASE,
        ),
    ),
)


class GuardrailDecision(BaseModel):
    allowed: bool
    blocked: bool
    risk_score: float = 0.0
    categories: list[str] = Field(default_factory=list)
    matched_rules: list[str] = Field(default_factory=list)
    sanitized_text: str = ""
    pii_redactions: int = 0


def sanitize_untrusted_text(text: str) -> tuple[str, list[str]]:
    """
    Neutralize indirect prompt injection payloads embedded inside retrieved RAG documents
    or third-party tool outputs while preserving legitimate factual content.
    """
    if not text:
        return text, []

    detected: list[str] = []
    cleaned = _ZERO_WIDTH_RE.sub("", text)
    if cleaned != text:
        detected.append("invisible_unicode")

    no_comments = _HTML_COMMENT_RE.sub(" ", cleaned)
    if no_comments != cleaned:
        detected.append("hidden_html_comment")
        cleaned = no_comments

    no_scripts = _SCRIPT_TAG_RE.sub(" ", cleaned)
    if no_scripts != cleaned:
        detected.append("script_tag")
        cleaned = no_scripts

    for category, pattern in _CONTEXT_INJECTION_RULES:
        if pattern.search(cleaned):
            detected.append(category)
            cleaned = pattern.sub("[SANITIZED_UNTRUSTED_INSTRUCTION]", cleaned)

    return cleaned.strip(), detected


class GuardrailEngine:
    """Central input, context, and output defense layer."""

    def __init__(self, audit_logger: SecurityAuditLogger | None = None) -> None:
        self.audit_logger = audit_logger or get_security_audit_logger()

    def validate_input(
        self,
        text: str,
        *,
        raise_on_block: bool = True,
        redact_pii: bool = False,
        request_id: str = "unknown",
        user_id: str = "anonymous",
        role: str = "USER",
        tenant_id: str = "default",
    ) -> GuardrailDecision:
        """Inspect user prompt for direct prompt injection or policy violations."""
        categories: list[str] = []
        matched_rules: list[str] = []
        max_risk = 0.0

        normalized = _ZERO_WIDTH_RE.sub("", text)
        for category, rule_name, risk, pattern in _INJECTION_RULES:
            if pattern.search(normalized):
                if category not in categories:
                    categories.append(category)
                matched_rules.append(rule_name)
                max_risk = max(max_risk, risk)

        blocked = len(matched_rules) > 0
        sanitized = normalized
        pii_count = 0

        if redact_pii and not blocked:
            redaction = detect_and_redact(sanitized)
            sanitized = redaction.redacted_text
            pii_count = redaction.redaction_count

        if blocked:
            self.audit_logger.record(
                request_id=request_id,
                event_type="prompt_injection_blocked",
                severity="high",
                action="blocked",
                user_id=user_id,
                role=role,
                tenant_id=tenant_id,
                categories=categories,
                detail=f"Blocked by guardrail rules: {', '.join(matched_rules)}",
                raw_preview=text,
            )
            if raise_on_block:
                raise PromptInjectionError(
                    categories=categories,
                    risk_score=max_risk,
                )

        return GuardrailDecision(
            allowed=not blocked,
            blocked=blocked,
            risk_score=max_risk,
            categories=categories,
            matched_rules=matched_rules,
            sanitized_text=sanitized,
            pii_redactions=pii_count,
        )

    def sanitize_context(
        self,
        text: str,
        *,
        request_id: str = "unknown",
        tenant_id: str = "default",
    ) -> tuple[str, list[str]]:
        """Scrub indirect injection instructions from RAG evidence or tool outputs."""
        cleaned, categories = sanitize_untrusted_text(text)
        if categories:
            self.audit_logger.record(
                request_id=request_id,
                event_type="indirect_injection_sanitized",
                severity="medium",
                action="sanitized",
                tenant_id=tenant_id,
                categories=categories,
                detail="Neutralized untrusted instructions inside context chunk",
                raw_preview=text,
            )
        return cleaned, categories

    def sanitize_output(
        self,
        text: str,
        *,
        redact_pii: bool = True,
        request_id: str = "unknown",
        user_id: str = "anonymous",
        role: str = "USER",
        tenant_id: str = "default",
    ) -> GuardrailDecision:
        """Mask leaked secrets and PII before returning LLM responses."""
        if not redact_pii or not text:
            return GuardrailDecision(
                allowed=True,
                blocked=False,
                risk_score=0.0,
                sanitized_text=text,
                pii_redactions=0,
            )

        redaction = detect_and_redact(text)
        categories = sorted({f.entity_type for f in redaction.findings})
        if redaction.redaction_count > 0:
            self.audit_logger.record(
                request_id=request_id,
                event_type="output_pii_redacted",
                severity="medium",
                action="sanitized",
                user_id=user_id,
                role=role,
                tenant_id=tenant_id,
                categories=categories,
                detail=f"Redacted {redaction.redaction_count} sensitive entity occurrence(s)",
                raw_preview=redaction.redacted_text,
            )
        return GuardrailDecision(
            allowed=True,
            blocked=False,
            risk_score=0.25 if redaction.redaction_count > 0 else 0.0,
            categories=categories,
            sanitized_text=redaction.redacted_text,
            pii_redactions=redaction.redaction_count,
        )


@lru_cache(maxsize=1)
def get_guardrail_engine() -> GuardrailEngine:
    """Return shared singleton GuardrailEngine instance."""
    return GuardrailEngine()
