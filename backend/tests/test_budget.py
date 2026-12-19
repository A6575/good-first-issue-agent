from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlmodel import Session

from app.core.budget import (
    BudgetGuard,
    DailyBudgetExceeded,
    IpDailyExceeded,
    IpDailyGuard,
    IpRateLimiter,
    hash_ip,
    seconds_until_utc_midnight,
    today_key,
)
from app.db.engine import SqliteBackend, create_engine_for, init_db
from app.db.models import JobBudget


@pytest.fixture
def session_factory(tmp_path):
    engine = create_engine_for(SqliteBackend(tmp_path / "budget.db"))
    init_db(engine)
    return lambda: Session(engine)


def test_today_key_is_utc_date() -> None:
    moment = datetime(2026, 12, 13, 23, 30, tzinfo=UTC)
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
    now = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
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


def test_hash_ip_hides_the_address() -> None:
    digest = hash_ip("203.0.113.7", "sal")

    assert len(digest) == 64
    assert "203.0.113.7" not in digest
    assert digest == hash_ip("203.0.113.7", "sal")
    assert digest != hash_ip("203.0.113.7", "otra-sal")


def test_seconds_until_midnight_is_retry_after() -> None:
    now = datetime(2026, 12, 13, 23, 30, tzinfo=UTC)

    assert seconds_until_utc_midnight(now) == 1800


def test_ip_daily_guard_stops_at_limit(session_factory) -> None:
    guard = IpDailyGuard(session_factory, limit=2)

    assert guard.remaining("h") == 2
    assert guard.consume("h") == 1
    assert guard.consume("h") == 0
    assert guard.remaining("h") == 0
    with pytest.raises(IpDailyExceeded) as exc:
        guard.consume("h")
    assert exc.value.retry_after > 0


def test_ip_daily_guard_is_per_ip(session_factory) -> None:
    guard = IpDailyGuard(session_factory, limit=1)
    guard.consume("a")

    assert guard.remaining("a") == 0
    assert guard.remaining("b") == 1


def test_ip_daily_guard_resets_next_day(session_factory) -> None:
    now = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
    guard = IpDailyGuard(session_factory, limit=1, clock=lambda: now)
    guard.consume("h")

    tomorrow = IpDailyGuard(session_factory, limit=1, clock=lambda: now + timedelta(days=1))
    assert tomorrow.remaining("h") == 1


def test_job_budget_has_its_own_table(session_factory) -> None:
    live = BudgetGuard(session_factory, limit=10)
    job = BudgetGuard(session_factory, limit=10, table=JobBudget)

    assert job.consume(3) == 7
    assert job.used() == 3
    assert live.used() == 0


def test_ip_daily_refund_gives_the_search_back(session_factory) -> None:
    guard = IpDailyGuard(session_factory, limit=2)
    guard.consume("h")

    guard.refund("h")

    assert guard.remaining("h") == 2


def test_budget_refund_gives_the_llm_call_back(session_factory) -> None:
    guard = BudgetGuard(session_factory, limit=2)
    guard.consume()
    guard.consume()
    assert guard.remaining() == 0

    guard.refund()

    assert guard.remaining() == 1


def test_ip_limiter_prunes_expired_keys() -> None:
    clock = {"now": 0.0}
    limiter = IpRateLimiter(max_requests=2, window_seconds=10, clock=lambda: clock["now"])

    assert limiter.allow("1.1.1.1") is True
    clock["now"] = 20.0
    assert limiter.retry_after("1.1.1.1") == 0
    assert "1.1.1.1" not in limiter._hits
