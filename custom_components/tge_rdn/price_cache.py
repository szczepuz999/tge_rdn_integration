"""Price cache and TGE request guard (pure module, no Home Assistant imports).

TGE RDN prices for a day are final once published, so a complete day is never
fetched again. Every network request goes through `FetchGuard`: at most one
refresh attempt per `MIN_SPACING`, and exponential backoff after failures. This
holds no matter how often a client calls `homeassistant.update_entity`, so an
external retry loop cannot hammer tge.pl (which rate-limits/blocks the IP).
"""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from typing import Any, Awaitable, Callable, Dict, Optional

_LOGGER = logging.getLogger(__name__)

MIN_SPACING = timedelta(minutes=5)
BACKOFF_BASE = timedelta(minutes=5)
BACKOFF_MAX = timedelta(minutes=60)
# Fixing I results for the next day are published around noon.
TOMORROW_FROM = time(12, 0)
# A full day has 24 hours (23 on the spring DST day, 25 in autumn).
MIN_COMPLETE_HOURS = 23


class FetchError(Exception):
    """Network-level failure: timeout, HTTP error, unexpected page (WAF/captcha)."""


def is_complete(day: Optional[Dict[str, Any]]) -> bool:
    """True if the day has prices for all hours (final, never re-fetched)."""
    return bool(day) and len(day.get("hourly_data") or []) >= MIN_COMPLETE_HOURS


def _is_for(day: Optional[Dict[str, Any]], d) -> bool:
    return bool(day) and day.get("date") == d.isoformat()


def _parse_dt(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


class FetchGuard:
    """Rate limit and exponential backoff for requests to tge.pl."""

    def __init__(self, failures: int = 0, next_allowed: Optional[datetime] = None) -> None:
        self.failures = failures
        self.next_allowed = next_allowed

    def allowed(self, now: datetime) -> bool:
        return self.next_allowed is None or now >= self.next_allowed

    def record_success(self, now: datetime) -> None:
        self.failures = 0
        self.next_allowed = now + MIN_SPACING

    def record_failure(self, now: datetime) -> timedelta:
        self.failures += 1
        delay = min(BACKOFF_BASE * (2 ** (self.failures - 1)), BACKOFF_MAX)
        self.next_allowed = now + delay
        return delay


FetchDay = Callable[[datetime], Awaitable[Optional[Dict[str, Any]]]]


class PriceCache:
    """Today/tomorrow prices that survive fetch errors and restarts."""

    def __init__(self) -> None:
        self.today: Optional[Dict[str, Any]] = None
        self.tomorrow: Optional[Dict[str, Any]] = None
        self.guard = FetchGuard()
        self.last_error: Optional[str] = None
        self.last_fetch: Optional[datetime] = None

    # -- persistence -------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "today": self.today,
            "tomorrow": self.tomorrow,
            "failures": self.guard.failures,
            "next_allowed": self.guard.next_allowed.isoformat() if self.guard.next_allowed else None,
            "last_error": self.last_error,
            "last_fetch": self.last_fetch.isoformat() if self.last_fetch else None,
        }

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "PriceCache":
        cache = cls()
        if not isinstance(data, dict):
            return cache
        cache.today = data.get("today")
        cache.tomorrow = data.get("tomorrow")
        cache.guard = FetchGuard(int(data.get("failures") or 0), _parse_dt(data.get("next_allowed")))
        cache.last_error = data.get("last_error")
        cache.last_fetch = _parse_dt(data.get("last_fetch"))
        return cache

    # -- refresh -----------------------------------------------------------
    def _rotate(self, today) -> None:
        """Drop stale days; at midnight yesterday's 'tomorrow' becomes 'today'."""
        tomorrow = today + timedelta(days=1)
        if not _is_for(self.today, today):
            self.today = self.tomorrow if _is_for(self.tomorrow, today) else None
        if not _is_for(self.tomorrow, tomorrow):
            self.tomorrow = None

    def needs_fetch(self, now: datetime) -> bool:
        self._rotate(now.date())
        need_tomorrow = now.time() >= TOMORROW_FROM and not is_complete(self.tomorrow)
        return not is_complete(self.today) or need_tomorrow

    async def refresh(self, now: datetime, fetch_day: FetchDay) -> bool:
        """Fetch what is missing, if the guard allows it. Returns True if a request
        was made (cache or guard state changed and should be persisted).

        `fetch_day(date)` returns the day dict, None if TGE has no prices for
        that date yet, or raises FetchError on a network-level failure.
        """
        if not self.needs_fetch(now):
            return False
        if not self.guard.allowed(now):
            _LOGGER.debug(
                "TGE request skipped (backoff until %s, failures %d)",
                self.guard.next_allowed, self.guard.failures,
            )
            return False

        changed = False
        try:
            if not is_complete(self.today):
                day = await fetch_day(now)
                if _is_for(day, now.date()) and len(day["hourly_data"]) >= len(
                    (self.today or {}).get("hourly_data") or []
                ):
                    self.today = day
                    changed = True
            if now.time() >= TOMORROW_FROM and not is_complete(self.tomorrow):
                tomorrow = now + timedelta(days=1)
                day = await fetch_day(tomorrow)
                if _is_for(day, tomorrow.date()):
                    self.tomorrow = day
                    changed = True
        except FetchError as err:
            delay = self.guard.record_failure(now)
            self.last_error = str(err)
            _LOGGER.warning(
                "❌ TGE fetch failed (%d in a row): %s. Next attempt not before %s (+%d min); "
                "cached prices are kept.",
                self.guard.failures, err, self.guard.next_allowed.strftime("%H:%M"),
                delay.total_seconds() // 60,
            )
            return True

        self.guard.record_success(now)
        self.last_error = None
        self.last_fetch = now
        return True

    def snapshot(self, now: datetime) -> Dict[str, Any]:
        """Coordinator data (same keys as before, plus fetch diagnostics)."""
        return {
            "today": self.today,
            "tomorrow": self.tomorrow,
            "last_update": now,
            "last_fetch": self.last_fetch,
            "last_fetch_error": self.last_error,
            "fetch_failures": self.guard.failures,
            "next_fetch_allowed": self.guard.next_allowed,
        }
