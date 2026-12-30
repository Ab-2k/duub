"""DB-backed per-IP and global rate limiting to protect API quota.

Storing hashed client IPs in SQLite (instead of only in memory) means rate
limits survive server restarts and deploys without needing Redis or storing
raw visitor IP addresses.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Request

from app.config import Settings
from app.db import count_runs_since


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    reason: str | None = None
    retry_after_seconds: int | None = None


def extract_client_ip(request: Request) -> str:
    """Read client IP, respecting X-Forwarded-For behind Render's proxy."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def hash_ip(ip: str, salt: str) -> str:
    """Return a deterministic salted SHA-256 hash so raw IPs are never stored."""
    payload = f"{salt}:{ip}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def check_rate_limit(settings: Settings, ip_hash: str) -> RateLimitResult:
    """Check short window (per IP), daily cap (per IP), and global daily cap."""
    if not settings.rate_limit_enabled:
        return RateLimitResult(allowed=True)
    now = datetime.now(timezone.utc)

    short_since = (now - timedelta(seconds=settings.rate_limit_short_window_seconds)).isoformat()
    short_count = count_runs_since(
        settings.database_path,
        since_iso=short_since,
        client_ip_hash=ip_hash,
    )
    if short_count >= settings.rate_limit_short_count:
        minutes = max(1, settings.rate_limit_short_window_seconds // 60)
        return RateLimitResult(
            allowed=False,
            reason=f"You've created {settings.rate_limit_short_count} games in the last {minutes} minutes. Please take a short breather and try again.",
            retry_after_seconds=settings.rate_limit_short_window_seconds,
        )

    day_since = (now - timedelta(hours=24)).isoformat()
    daily_ip_count = count_runs_since(
        settings.database_path,
        since_iso=day_since,
        client_ip_hash=ip_hash,
    )
    if daily_ip_count >= settings.rate_limit_daily_ip:
        return RateLimitResult(
            allowed=False,
            reason="You've reached today's limit for generating new games. Please come back tomorrow!",
            retry_after_seconds=3600,
        )

    daily_global_count = count_runs_since(
        settings.database_path,
        since_iso=day_since,
        client_ip_hash=None,
    )
    if daily_global_count >= settings.rate_limit_daily_global:
        return RateLimitResult(
            allowed=False,
            reason="The site has reached its daily game generation quota. Existing shareable games still work—please try creating a new one tomorrow!",
            retry_after_seconds=3600,
        )

    return RateLimitResult(allowed=True)
