from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session

from app.core.budget import BudgetGuard, DailyBudgetExceeded, IpRateLimiter, today_key
from app.db.engine import SqliteBackend, create_engine_for, init_db


@pytest.fixture
def session_factory(tmp_path):
    engine = create_engine_for(SqliteBackend(tmp_path / "budget.db"))
    init_db(engine)
    return lambda: Session(engine)


def test_today_key_is_utc_date() -> None:
    moment = datetime(2026, 12, 13, 23, 30, tzinfo=timezone.utc)
    assert today_key(moment) == "2026-12-13"
    assert today_key(moment.astimezone(timezone(timedelta(hours=-5)))) == "2026-12-13"


def test_consume_stops_at_limit(session_factory) -> None:
    guard = BudgetGuard(session_factory, limit=2)
    assert guard.remaining() == 2
    assert guard.consume() == 1
    assert guard.consume() == 0
    assert guard.remaining() == 0
    with pytest.raises(DailyBudgetExceeded):
        guard.consume()


def test_budget_resets_next_day(session_factory) -> None:
    now = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    guard = BudgetGuard(session_factory, limit=1, clock=lambda: now)
    guard.consume()

    tomorrow = BudgetGuard(session_factory, limit=1, clock=lambda: now + timedelta(days=1))
    assert tomorrow.remaining() == 1


def test_ip_limiter_window() -> None:
    clock = {"now": 0.0}
    limiter = IpRateLimiter(max_requests=2, window_seconds=10, clock=lambda: clock["now"])

    assert limiter.allow("1.1.1.1") is True
    assert limiter.allow("1.1.1.1") is True
    assert limiter.allow("1.1.1.1") is False
    assert limiter.retry_after("1.1.1.1") >= 1
    assert limiter.allow("2.2.2.2") is True

    clock["now"] = 11.0
    assert limiter.allow("1.1.1.1") is True
