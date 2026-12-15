"""Heurísticas deterministas sobre issues de GitHub.

Ver AGENTS.md regla 2: solo señales que la API de GitHub ofrece de verdad.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from app.db.models import utcnow

if TYPE_CHECKING:  # evita el import circular github_client -> heuristics
    from app.services.github_client import IssueItem, RepoInfo

MAX_BODY_CHARS = 1500
MAX_COMMENTS = 10
MAX_REPO_IDLE_DAYS = 90


def body_snippet(body: str | None, limit: int = MAX_BODY_CHARS) -> str:
    if not body:
        return ""
    text = body.strip()
    return text if len(text) <= limit else text[:limit]


def is_unassigned(item: IssueItem) -> bool:
    return not item.assignees


def has_no_pull_request(item: IssueItem) -> bool:
    return not item.has_pull_request


def is_low_complexity(item: IssueItem) -> bool:
    return item.comments_count <= MAX_COMMENTS


def _as_naive_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def repo_is_alive(repo: RepoInfo | None, now: datetime | None = None) -> bool:
    if repo is None or repo.archived or repo.pushed_at is None:
        return False
    current = _as_naive_utc(now if now is not None else utcnow())
    return current - _as_naive_utc(repo.pushed_at) <= timedelta(days=MAX_REPO_IDLE_DAYS)


def passes_heuristics(
    item: IssueItem, repo: RepoInfo | None, now: datetime | None = None
) -> bool:
    """True si el issue es apto para un recién llegado. No usa "horas estimadas"."""
    return (
        is_unassigned(item)
        and has_no_pull_request(item)
        and is_low_complexity(item)
        and repo_is_alive(repo, now)
    )
