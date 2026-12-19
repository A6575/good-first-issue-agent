"""Daily LLM cap in Neon + in-memory per-IP limit.

See AGENTS.md rule 7: it is checked before any LLM call.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.config import get_settings
from app.db.models import DailyBudget, IpDailyUsage, utcnow

log = logging.getLogger(__name__)


class DailyBudgetExceeded(Exception):
    """The daily LLM call cap was reached."""


def today_key(now: datetime | None = None) -> str:
    return (now or utcnow()).astimezone(UTC).strftime("%Y-%m-%d")


class BudgetGuard:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        *,
        limit: int | None = None,
        clock: Callable[[], datetime] = utcnow,
        table: type = DailyBudget,
    ) -> None:
        self._session_factory = session_factory
        self._limit = limit
        self._clock = clock
        self._table = table

    @property
    def limit(self) -> int:
        return self._limit if self._limit is not None else get_settings().daily_llm_budget

    def used(self) -> int:
        with self._session_factory() as session:
            row = session.get(self._table, today_key(self._clock()))
            return row.llm_calls if row else 0

    def remaining(self) -> int:
        return max(0, self.limit - self.used())

    def _consume_once(self, calls: int) -> int:
        with self._session_factory() as session:
            day = today_key(self._clock())
            row = session.exec(
                select(self._table)
                .where(self._table.date_utc == day)
                .with_for_update()
            ).one_or_none()
            if row is None:
                row = self._table(date_utc=day, llm_calls=0)
            if row.llm_calls + calls > self.limit:
                raise DailyBudgetExceeded(f"tope diario de {self.limit} llamadas alcanzado")
            row.llm_calls += calls
            session.add(row)
            session.commit()
            return max(0, self.limit - row.llm_calls)

    def consume(self, calls: int = 1) -> int:
        """Take `calls` from today. Raise `DailyBudgetExceeded` if they do not fit.

        It locks the day row so two requests cannot spend the same last unit.
        """
        try:
            return self._consume_once(calls)
        except IntegrityError:
            # Two requests inserted the same day row at once: retry one time.
            return self._consume_once(calls)

    def refund(self, calls: int = 1) -> None:
        """Give back `calls` when a provider error prevented the LLM call from completing."""
        if calls <= 0:
            return
        with self._session_factory() as session:
            day = today_key(self._clock())
            row = session.exec(
                select(self._table)
                .where(self._table.date_utc == day)
                .with_for_update()
            ).one_or_none()
            if row is None or row.llm_calls <= 0:
                return
            row.llm_calls = max(0, row.llm_calls - calls)
            session.add(row)
            session.commit()


class IpRateLimiter:
    """In-memory sliding window (per serverless instance on Vercel / single local worker)."""

    def __init__(
        self,
        *,
        max_requests: int = 5,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max = max_requests
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float] | None:
        hits = self._hits.get(key)
        if hits is None:
            return None
        while hits and now - hits[0] > self._window:
            hits.popleft()
        if not hits:
            del self._hits[key]
            return None
        return hits

    def allow(self, key: str) -> bool:
        with self._lock:
            now = self._clock()
            hits = self._prune(key, now)
            if hits is None:
                hits = deque()
                self._hits[key] = hits
            elif len(hits) >= self._max:
                return False
            hits.append(now)
            return True

    def retry_after(self, key: str) -> int:
        with self._lock:
            now = self._clock()
            hits = self._prune(key, now)
            if not hits:
                return 0
            return max(1, int(self._window - (now - hits[0])) + 1)


# --- daily cap per IP --------------------------------------------------------
_SALT: str | None = None


def _salt() -> str:
    """Fixed salt from the environment. Without it the quota resets on restart."""
    global _SALT
    if _SALT is None:
        configured = get_settings().ip_hash_salt.strip()
        if configured:
            _SALT = configured
        else:
            log.warning(
                "IP_HASH_SALT is empty: using one random salt per process "
                "(the daily per-IP quota resets on restart)"
            )
            _SALT = secrets.token_hex(16)
    return _SALT


def reset_salt() -> None:
    """Tests only: forget the cached salt."""
    global _SALT
    _SALT = None


def hash_ip(ip: str, salt: str | None = None) -> str:
    """Salted SHA-256: no IP is stored in clear text in the database."""
    value = salt if salt is not None else _salt()
    return hashlib.sha256(f"{value}:{ip}".encode()).hexdigest()


def seconds_until_utc_midnight(now: datetime | None = None) -> int:
    """Seconds until the next 00:00 UTC. This is the `Retry-After` of the daily cap."""
    current = (now or utcnow()).astimezone(UTC)
    tomorrow = (current + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((tomorrow - current).total_seconds()))


class IpDailyExceeded(Exception):
    """The IP used all its searches for the day."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"tope diario por IP alcanzado; vuelve en {retry_after} s")
        self.retry_after = retry_after


class IpDailyGuard:
    """Daily cap per IP in the `IpDailyUsage` table.

    One search is reserved before calling GitHub and given back with `refund`
    when the search fails. So a provider error does not spend the quota.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
        *,
        limit: int | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._session_factory = session_factory
        self._limit = limit
        self._clock = clock

    @property
    def limit(self) -> int:
        return self._limit if self._limit is not None else get_settings().ip_daily_limit

    def remaining(self, ip_hash: str) -> int:
        with self._session_factory() as session:
            row = session.get(IpDailyUsage, (ip_hash, today_key(self._clock())))
            return max(0, self.limit - (row.requests_count if row else 0))

    def _consume_once(self, ip_hash: str) -> int:
        day = today_key(self._clock())
        with self._session_factory() as session:
            row = session.exec(
                select(IpDailyUsage)
                .where(IpDailyUsage.ip_hash == ip_hash)
                .where(IpDailyUsage.date_utc == day)
                .with_for_update()
            ).one_or_none()
            if row is None:
                row = IpDailyUsage(ip_hash=ip_hash, date_utc=day, requests_count=1)
            elif row.requests_count + 1 > self.limit:
                raise IpDailyExceeded(seconds_until_utc_midnight(self._clock()))
            else:
                row.requests_count += 1
            session.add(row)
            session.commit()
            return max(0, self.limit - row.requests_count)

    def consume(self, ip_hash: str) -> int:
        """Add one search and return the remaining quota. Raise `IpDailyExceeded`."""
        try:
            return self._consume_once(ip_hash)
        except IntegrityError:
            # Two requests inserted the same row at once: retry one time.
            return self._consume_once(ip_hash)

    def refund(self, ip_hash: str) -> None:
        """Give the reservation back when the search did not complete."""
        day = today_key(self._clock())
        with self._session_factory() as session:
            row = session.exec(
                select(IpDailyUsage)
                .where(IpDailyUsage.ip_hash == ip_hash)
                .where(IpDailyUsage.date_utc == day)
                .with_for_update()
            ).one_or_none()
            if row is None or row.requests_count <= 0:
                return
            row.requests_count -= 1
            session.add(row)
            session.commit()
