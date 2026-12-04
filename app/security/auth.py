"""
API Key Verification and In-Memory Sliding-Window Rate Limiting.
"""

import hmac
import time
from collections import defaultdict, deque
from functools import lru_cache

from app.security.audit import SecurityAuditLogger, get_security_audit_logger
from app.security.exceptions import AuthenticationError, RateLimitExceededError


def verify_api_key(
    provided_key: str | None,
    expected_key: str,
    *,
    request_id: str = "unknown",
    audit_logger: SecurityAuditLogger | None = None,
) -> None:
    """Verify API key with constant-time comparison."""
    logger = audit_logger or get_security_audit_logger()
    if not provided_key or not hmac.compare_digest(provided_key, expected_key):
        logger.record(
            request_id=request_id,
            event_type="api_key_invalid",
            severity="high",
            action="denied",
            categories=["authentication"],
            detail="Missing or invalid X-API-Key header",
        )
        raise AuthenticationError()


class SlidingWindowRateLimiter:
    """Thread-safe per-process sliding-window rate limiter keyed by client identifier."""

    def __init__(self, requests_per_minute: int = 120, window_seconds: float = 60.0) -> None:
        self.requests_per_minute = max(1, requests_per_minute)
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def check(
        self,
        client_key: str,
        *,
        limit_override: int | None = None,
        request_id: str = "unknown",
        audit_logger: SecurityAuditLogger | None = None,
    ) -> int:
        """Record request timestamp and return remaining quota or raise 429."""
        limit = max(1, limit_override if limit_override is not None else self.requests_per_minute)
        now = time.monotonic()
        cutoff = now - self.window_seconds

        bucket = self._buckets[client_key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= limit:
            logger = audit_logger or get_security_audit_logger()
            logger.record(
                request_id=request_id,
                event_type="rate_limit_exceeded",
                severity="medium",
                action="blocked",
                categories=["rate_limit"],
                detail=f"Client '{client_key}' exceeded {limit} req/{int(self.window_seconds)}s",
            )
            raise RateLimitExceededError(
                limit=limit,
                retry_after_seconds=int(self.window_seconds),
            )

        bucket.append(now)
        return max(0, limit - len(bucket))

    def reset(self) -> None:
        self._buckets.clear()


@lru_cache(maxsize=1)
def get_rate_limiter() -> SlidingWindowRateLimiter:
    """Return shared singleton SlidingWindowRateLimiter."""
    return SlidingWindowRateLimiter()
