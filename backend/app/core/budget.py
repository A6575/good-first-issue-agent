"""Tope diario de LLM en Neon + límite por IP en memoria.

Ver AGENTS.md regla 7: se comprueba antes de cualquier llamada al LLM.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone

from sqlmodel import Session

from app.core.config import get_settings
from app.db.models import DailyBudget, utcnow


class DailyBudgetExceeded(Exception):
    """Se alcanzó el tope diario de llamadas al LLM."""


def today_key(now: datetime | None = None) -> str:
    return (now or utcnow()).astimezone(timezone.utc).strftime("%Y-%m-%d")


class BudgetGuard:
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
        return self._limit if self._limit is not None else get_settings().daily_llm_budget

    def used(self) -> int:
        with self._session_factory() as session:
            row = session.get(DailyBudget, today_key(self._clock()))
            return row.llm_calls if row else 0

    def remaining(self) -> int:
        return max(0, self.limit - self.used())

    def consume(self, calls: int = 1) -> int:
        """Descuenta `calls` del día. Lanza `DailyBudgetExceeded` si no cabe."""
        with self._session_factory() as session:
            day = today_key(self._clock())
            row = session.get(DailyBudget, day)
            if row is None:
                row = DailyBudget(date_utc=day, llm_calls=0)
            if row.llm_calls + calls > self.limit:
                raise DailyBudgetExceeded(f"tope diario de {self.limit} llamadas alcanzado")
            row.llm_calls += calls
            session.add(row)
            session.commit()
            return max(0, self.limit - row.llm_calls)


class IpRateLimiter:
    """Ventana deslizante en memoria: suficiente con 1 worker en Render."""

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

    def _prune(self, key: str, now: float) -> deque[float]:
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] > self._window:
            hits.popleft()
        return hits

    def allow(self, key: str) -> bool:
        with self._lock:
            now = self._clock()
            hits = self._prune(key, now)
            if len(hits) >= self._max:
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
