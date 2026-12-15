"""Construcción e inyección de dependencias del endpoint.

Un único punto crea los servicios reales; los tests inyectan los suyos con
`configure_services`.
"""

from __future__ import annotations

from sqlmodel import Session

from app.core.budget import BudgetGuard, IpDailyGuard, IpRateLimiter
from app.db.engine import get_engine, init_db
from app.services.agent import Services
from app.services.github_client import SqlETagStore, make_github_source
from app.services.issue_store import CachedIssueSource
from app.services.llm_client import make_llm_client


def _session_factory() -> Session:
    return Session(get_engine())


def build_services() -> Services:
    init_db()
    source = CachedIssueSource(
        make_github_source(etag_store=SqlETagStore(_session_factory)), _session_factory
    )
    return Services(
        source=source,
        session_factory=_session_factory,
        budget=BudgetGuard(_session_factory),
        llm=make_llm_client(),
        limiter=IpRateLimiter(max_requests=5, window_seconds=60),
        ip_daily=IpDailyGuard(_session_factory),
    )


_SERVICES: Services | None = None


def configure_services(services: Services | None) -> None:
    """Solo para tests: inyecta dependencias propias (o vuelve a las reales)."""
    global _SERVICES
    _SERVICES = services


def services() -> Services:
    global _SERVICES
    if _SERVICES is None:
        _SERVICES = build_services()
    return _SERVICES
