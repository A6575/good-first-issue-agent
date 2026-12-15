from datetime import timedelta

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.db.engine import SqliteBackend, create_engine_for, init_db
from app.services.github_client import FixtureGitHubSource, SearchResult
from app.services.issue_store import CachedIssueSource
from app.db.models import utcnow


class CountingSource:
    def __init__(self) -> None:
        self.inner = FixtureGitHubSource()
        self.calls = 0
        self.repo_calls = 0

    async def search_issues(self, *, language=None, keywords=None, limit=30) -> SearchResult:
        self.calls += 1
        return await self.inner.search_issues(language=language, keywords=keywords, limit=limit)

    async def get_repo(self, full_name):
        self.repo_calls += 1
        return await self.inner.get_repo(full_name)


class Clock:
    def __init__(self) -> None:
        self.now = utcnow()

    def __call__(self):
        return self.now


@pytest.fixture
def engine(tmp_path) -> Engine:
    created = create_engine_for(SqliteBackend(tmp_path / "cache.db"))
    init_db(created)
    return created


def session_factory(engine: Engine):
    return lambda: Session(engine)


@pytest.mark.asyncio
async def test_second_search_comes_from_cache(engine: Engine) -> None:
    github = CountingSource()
    source = CachedIssueSource(github, session_factory(engine))

    first = await source.search_issues(language="python", limit=2)
    second = await source.search_issues(language="python", limit=2)

    assert github.calls == 1
    assert first.from_cache is False
    assert second.from_cache is True
    assert sorted(i.issue_id for i in second.items) == sorted(i.issue_id for i in first.items)
    assert len(second.items) == 2


@pytest.mark.asyncio
async def test_same_issue_keeps_a_row_per_query(engine: Engine) -> None:
    github = CountingSource()
    source = CachedIssueSource(github, session_factory(engine))

    await source.search_issues(language="python", limit=2)
    await source.search_issues(language="python", keywords=["support"], limit=2)
    again = await source.search_issues(language="python", limit=2)

    assert github.calls == 2
    assert again.from_cache is True
    assert len(again.items) == 2


@pytest.mark.asyncio
async def test_cache_expires_after_ttl(engine: Engine) -> None:
    github = CountingSource()
    clock = Clock()
    source = CachedIssueSource(github, session_factory(engine), ttl_hours=6, clock=clock)

    await source.search_issues(language="python", limit=2)
    clock.now = clock.now + timedelta(hours=7)
    result = await source.search_issues(language="python", limit=2)

    assert github.calls == 2
    assert result.from_cache is False


@pytest.mark.asyncio
async def test_get_repo_is_memoized(engine: Engine) -> None:
    github = CountingSource()
    source = CachedIssueSource(github, session_factory(engine))

    first = await source.get_repo("example/fastapi-kit")
    second = await source.get_repo("example/fastapi-kit")

    assert github.repo_calls == 1
    assert first is not None and second is first


@pytest.mark.asyncio
async def test_query_key_separates_searches(engine: Engine) -> None:
    github = CountingSource()
    source = CachedIssueSource(github, session_factory(engine))

    await source.search_issues(language="python", limit=2)
    other = await source.search_issues(language="python", keywords=["support"], limit=1)
    same = await source.search_issues(language="python", keywords=["support"], limit=1)

    assert github.calls == 2
    assert other.from_cache is False
    assert same.from_cache is True
