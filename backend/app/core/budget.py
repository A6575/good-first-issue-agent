"""Tope diario de LLM en Neon + límite por IP en memoria.

Ver AGENTS.md regla 7: se comprueba antes de cualquier llamada al LLM.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.config import get_settings
from app.db.models import DailyBudget, IpDailyUsage, utcnow

log = logging.getLogger(__name__)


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

    def consume(self, calls: int = 1) -> int:
        """Descuenta `calls` del día. Lanza `DailyBudgetExceeded` si no cabe."""
        with self._session_factory() as session:
            day = today_key(self._clock())
            row = session.get(self._table, day)
            if row is None:
                row = self._table(date_utc=day, llm_calls=0)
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


# --- tope diario por IP ------------------------------------------------------
_SALT: str | None = None


def _salt() -> str:
    """Sal fija desde el entorno. Sin sal fija, el cupo se reinicia al reiniciar."""
    global _SALT
    if _SALT is None:
        configured = get_settings().ip_hash_salt.strip()
        if configured:
            _SALT = configured
        else:
            log.warning(
                "IP_HASH_SALT vacío: se usa un sal aleatorio por proceso "
                "(el cupo diario por IP se reinicia al reiniciar)"
            )
            _SALT = secrets.token_hex(16)
    return _SALT


def reset_salt() -> None:
    """Solo para tests: olvida el sal cacheado."""
    global _SALT
    _SALT = None


def hash_ip(ip: str, salt: str | None = None) -> str:
    """SHA-256 con sal: en la base de datos no queda ninguna IP en claro."""
    value = salt if salt is not None else _salt()
    return hashlib.sha256(f"{value}:{ip}".encode("utf-8")).hexdigest()


def seconds_until_utc_midnight(now: datetime | None = None) -> int:
    """Segundos hasta el próximo 00:00 UTC. Es el `Retry-After` del tope diario."""
    current = (now or utcnow()).astimezone(timezone.utc)
    tomorrow = (current + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((tomorrow - current).total_seconds()))


class IpDailyExceeded(Exception):
    """La IP agotó sus búsquedas del día."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"tope diario por IP alcanzado; vuelve en {retry_after} s")
        self.retry_after = retry_after


class IpDailyGuard:
    """Tope diario por IP en la tabla `IpDailyUsage`.

    Se reserva una búsqueda antes de llamar a GitHub y se devuelve con `refund`
    si la búsqueda falla. Así un error del proveedor no gasta el cupo.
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
        """Suma una búsqueda y devuelve el cupo restante. Lanza `IpDailyExceeded`."""
        try:
            return self._consume_once(ip_hash)
        except IntegrityError:
            # Dos peticiones a la vez insertaron la misma fila: reintenta una vez.
            return self._consume_once(ip_hash)

    def refund(self, ip_hash: str) -> None:
        """Devuelve la reserva cuando la búsqueda no llegó a completarse."""
        with self._session_factory() as session:
            row = session.get(IpDailyUsage, (ip_hash, today_key(self._clock())))
            if row is None or row.requests_count <= 0:
                return
            row.requests_count -= 1
            session.add(row)
            session.commit()
