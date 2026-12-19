"""Cache GitHub searches in `IssueCache` with an expiry time.

The GitHub Search API sends no `ETag`, so `304` is not useful there. This
`GitHubSource` decorator avoids repeated calls: it stores the issues in Neon
next to the query signature and reuses them while they are fresh
(6 h TTL by default).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, select

from app.db.models import IssueCache, RepoCache, utcnow
from app.services.github_client import GitHubSource, IssueItem, RepoInfo, SearchResult

CACHE_TTL_HOURS = 6


def _as_utc(value: datetime) -> datetime:
    """SQLite drops tzinfo on read; normalize before comparing aware timestamps."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def query_key(language: str | None, keywords: list[str] | None, limit: int) -> str:
    payload = json.dumps(
        {
            "language": (language or "").lower(),
            "keywords": sorted(k.lower() for k in keywords or []),
            "limit": limit,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def _row_to_item(row: IssueCache) -> IssueItem:
    try:
        labels = json.loads(row.labels)
    except json.JSONDecodeError:
        labels = []
    return IssueItem(
        issue_id=row.issue_id,
        repo_full_name=row.repo_full_name,
        title=row.title,
        url=row.url,
        language=row.language,
        labels=labels,
        comments_count=row.comments_count,
        body=row.body_snippet,
        assignees=[],
        has_pull_request=False,
        updated_at=row.updated_at,
    )


class CachedIssueSource:
    """Decorator: same `GitHubSource`, but it reads `IssueCache` first."""

    def __init__(
        self,
        source: GitHubSource,
        session_factory: Callable[[], Session],
        *,
        ttl_hours: float = CACHE_TTL_HOURS,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._source = source
        self._session_factory = session_factory
        self._ttl = timedelta(hours=ttl_hours)
        self._clock = clock
        self._repos: dict[str, tuple[datetime, RepoInfo | None]] = {}

    # --- cache -------------------------------------------------------------
    def _read(self, key: str, limit: int, cutoff: datetime) -> list[IssueItem]:
        with self._session_factory() as session:
            rows = session.exec(
                select(IssueCache)
                .where(IssueCache.query_key == key)
                .where(IssueCache.fetched_at >= cutoff)
                .order_by(IssueCache.updated_at.desc())
                .limit(limit)
            ).all()
        return [_row_to_item(row) for row in rows]

    def _write(self, items: list[IssueItem], key: str, fetched_at: datetime) -> None:
        with self._session_factory() as session:
            for item in items:
                row_key = f"{key}:{item.issue_id}"
                row = session.get(IssueCache, row_key)
                if row is None:
                    row = IssueCache(
                        cache_key=row_key,
                        issue_id=item.issue_id,
                        repo_full_name=item.repo_full_name,
                    )
                row.query_key = key
                row.repo_full_name = item.repo_full_name
                row.title = item.title
                row.url = item.url
                row.language = item.language
                row.labels = json.dumps(item.labels)
                row.comments_count = item.comments_count
                row.body_snippet = item.body
                row.updated_at = item.updated_at or fetched_at
                row.fetched_at = fetched_at
                session.add(row)
            session.commit()

    # --- GitHubSource ------------------------------------------------------
    async def search_issues(
        self, *, language: str | None = None, keywords: list[str] | None = None, limit: int = 30
    ) -> SearchResult:
        now = self._clock()
        key = query_key(language, keywords, limit)
        cached = await asyncio.to_thread(self._read, key, limit, now - self._ttl)
        if len(cached) >= limit:
            return SearchResult(items=cached, from_cache=True)

        result = await self._source.search_issues(
            language=language, keywords=keywords, limit=limit
        )
        if result.not_modified:
            return result
        await asyncio.to_thread(self._write, result.items, key, now)
        return result

    def _read_repo(self, full_name: str, cutoff: datetime) -> RepoInfo | None:
        with self._session_factory() as session:
            row = session.get(RepoCache, full_name)
            if row is None or _as_utc(row.fetched_at) < _as_utc(cutoff):
                return None
            return RepoInfo(
                full_name=row.full_name,
                html_url=row.html_url,
                language=row.language,
                pushed_at=_as_utc(row.pushed_at) if row.pushed_at else None,
                archived=row.archived,
                stargazers_count=row.stargazers_count,
            )

    def _write_repo(self, repo: RepoInfo, fetched_at: datetime) -> None:
        with self._session_factory() as session:
            row = session.get(RepoCache, repo.full_name)
            if row is None:
                row = RepoCache(full_name=repo.full_name)
            row.html_url = repo.html_url
            row.language = repo.language
            row.pushed_at = repo.pushed_at
            row.archived = repo.archived
            row.stargazers_count = repo.stargazers_count
            row.fetched_at = fetched_at
            session.add(row)
            session.commit()

    async def get_repo(self, full_name: str) -> RepoInfo | None:
        now = self._clock()
        hit = self._repos.get(full_name)
        if hit is not None and now - hit[0] < self._ttl:
            return hit[1]
        cached = await asyncio.to_thread(self._read_repo, full_name, now - self._ttl)
        if cached is not None:
            self._repos[full_name] = (now, cached)
            return cached
        repo = await self._source.get_repo(full_name)
        self._repos[full_name] = (now, repo)
        if repo is not None:
            await asyncio.to_thread(self._write_repo, repo, now)
        return repo
