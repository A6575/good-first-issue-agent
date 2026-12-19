"""GitHub client with PAT, ETag/304 and payload trimming.

Two implementations of the same `GitHubSource` Protocol:
* `HttpGitHubSource`  → real network, with `If-None-Match`.
* `FixtureGitHubSource` → local JSON files, no network (tests and demos).

`ETagStore` is a Protocol too: memory for tests, the `HttpETag` table in production.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.db.models import HttpETag
from app.services.heuristics import body_snippet

GITHUB_API = "https://api.github.com"
FIXTURES_DIR = Path(__file__).resolve().parent.parent.parent / "tests" / "fixtures"

# The Search API does not return the repo language. Many repos set it as a label.
KNOWN_LANGUAGES = {
    "python",
    "javascript",
    "typescript",
    "go",
    "rust",
    "java",
    "kotlin",
    "ruby",
    "php",
    "csharp",
    "c++",
    "elixir",
}


class GitHubError(Exception):
    """GitHub error that must never become a 500."""


class GitHubRateLimited(GitHubError):
    """403 for the request limit (search: 30/min)."""

    def __init__(self, message: str, retry_after: int = 60) -> None:
        super().__init__(message)
        self.retry_after = max(1, retry_after)


class IssueItem(BaseModel):
    issue_id: int
    repo_full_name: str
    title: str
    url: str
    language: str = ""
    labels: list[str] = Field(default_factory=list)
    comments_count: int = 0
    body: str = ""
    assignees: list[str] = Field(default_factory=list)
    has_pull_request: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RepoInfo(BaseModel):
    full_name: str
    html_url: str = ""
    language: str = ""
    pushed_at: datetime | None = None
    archived: bool = False
    stargazers_count: int = 0


@dataclass(frozen=True)
class SearchResult:
    items: list[IssueItem] = field(default_factory=list)
    not_modified: bool = False
    from_cache: bool = False


class ETagStore(Protocol):
    async def get(self, url: str) -> str | None: ...

    async def set(self, url: str, etag: str) -> None: ...


class MemoryETagStore:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    async def get(self, url: str) -> str | None:
        return self._data.get(url)

    async def set(self, url: str, etag: str) -> None:
        self._data[url] = etag


class SqlETagStore:
    """Persist the ETags in the `HttpETag` table.

    The driver is synchronous, so it runs in a separate thread.
    """

    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._session_factory = session_factory

    def _read(self, url: str) -> str | None:
        with self._session_factory() as session:
            row = session.get(HttpETag, url)
            return row.etag if row else None

    def _write(self, url: str, etag: str) -> None:
        with self._session_factory() as session:
            row = session.get(HttpETag, url)
            if row is None:
                session.add(HttpETag(url=url, etag=etag))
            else:
                row.etag = etag
            session.commit()

    async def get(self, url: str) -> str | None:
        return await asyncio.to_thread(self._read, url)

    async def set(self, url: str, etag: str) -> None:
        await asyncio.to_thread(self._write, url, etag)


class GitHubSource(Protocol):
    async def search_issues(
        self, *, language: str | None = None, keywords: list[str] | None = None, limit: int = 30
    ) -> SearchResult: ...

    async def get_repo(self, full_name: str) -> RepoInfo | None: ...


MAX_QUERY_TERMS = 5


def build_query(language: str | None, keywords: list[str] | None) -> str:
    """Build the Search API query.

    The language goes as a `language:` qualifier (GitHub applies it to the repo)
    and topics go as a quoted OR inside title and body. Without `sort`, GitHub
    orders by relevance, which is what we want.
    """
    parts = [
        'label:"good first issue"',
        "is:issue",
        "state:open",
        "no:assignee",
        "archived:false",
    ]
    if language and language.strip():
        lang = language.strip()
        # Some Linguist names have spaces ("Visual Basic .NET").
        parts.append(f'language:"{lang}"' if " " in lang else f"language:{lang}")
    terms = [term.strip() for term in (keywords or []) if term and term.strip()]
    if terms:
        clause = " OR ".join(f'"{term}"' for term in terms[:MAX_QUERY_TERMS])
        parts.append(f"({clause}) in:title,body")
    return " ".join(parts)


def _repo_from_api_url(repository_url: str) -> str:
    marker = "/repos/"
    if marker in repository_url:
        return repository_url.split(marker, 1)[1]
    return ""


def _retry_after_seconds(response: httpx.Response) -> int:
    """Seconds to wait from `Retry-After` or `X-RateLimit-Reset`; 60 by default."""
    retry_after = response.headers.get("retry-after")
    if retry_after and retry_after.strip().isdigit():
        return int(retry_after.strip())
    reset = response.headers.get("x-ratelimit-reset")
    if reset and reset.strip().isdigit():
        return max(1, int(reset.strip()) - int(time.time()))
    return 60


class HttpGitHubSource:
    def __init__(
        self,
        token: str,
        *,
        etag_store: ETagStore | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        base_url: str = GITHUB_API,
        timeout: float = 15.0,
    ) -> None:
        self._token = token
        self._etags = etag_store or MemoryETagStore()
        self._transport = transport
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self.rate_limit_remaining: int | None = None

    @property
    def headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "good-first-issue-agent",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            headers=self.headers,
            timeout=self._timeout,
            transport=self._transport,
        )

    async def _get_json(
        self,
        client: httpx.AsyncClient,
        path: str,
        params: dict | None = None,
        *,
        use_etag: bool = True,
    ) -> tuple[dict | None, bool]:
        """Return (json, not_modified). A 304 does not count against the quota."""
        request = client.build_request("GET", path, params=params)
        etag_key = str(request.url)
        etag = await self._etags.get(etag_key) if use_etag else None
        if etag:
            request.headers["If-None-Match"] = etag

        response = await client.send(request)
        remaining = response.headers.get("X-RateLimit-Remaining")
        if remaining is not None:
            self.rate_limit_remaining = int(remaining)

        if response.status_code == 304:
            return None, True

        if response.status_code == 403 and "rate limit" in response.text.lower():
            try:
                message = str(response.json().get("message", ""))
            except ValueError:
                message = response.text[:200]
            retry_after = _retry_after_seconds(response)
            raise GitHubRateLimited(
                "GitHub devolvió 403: límite de peticiones alcanzado "
                f"(límite={response.headers.get('x-ratelimit-limit')}, "
                f"restante={response.headers.get('x-ratelimit-remaining')}, "
                f"espera={retry_after}s): {message[:200]}",
                retry_after=retry_after,
            )
        if response.status_code >= 400:
            raise GitHubError(f"GitHub HTTP {response.status_code}: {response.text[:200]}")
        new_etag = response.headers.get("ETag")
        if new_etag:
            await self._etags.set(etag_key, new_etag)
        return response.json(), False

    async def search_issues(
        self, *, language: str | None = None, keywords: list[str] | None = None, limit: int = 30
    ) -> SearchResult:
        params = {
            "q": build_query(language, keywords),
            "per_page": max(1, min(limit, 100)),
        }
        async with self._client() as client:
            data, not_modified = await self._get_json(client, "/search/issues", params)

        if not_modified or data is None:
            return SearchResult(items=[], not_modified=True)

        items = [item for raw in data.get("items", []) if (item := self._to_issue(raw))]
        return SearchResult(items=items)

    async def get_repo(self, full_name: str) -> RepoInfo | None:
        path = f"/repos/{full_name}"
        async with self._client() as client:
            data, not_modified = await self._get_json(client, path)
            if not_modified:
                # The 304 confirms nothing changed, but we still need the payload.
                data, _ = await self._get_json(client, path, use_etag=False)

        if data is None:
            return None
        return RepoInfo(
            full_name=data.get("full_name", full_name),
            html_url=data.get("html_url", ""),
            language=data.get("language") or "",
            pushed_at=data.get("pushed_at"),
            archived=bool(data.get("archived")),
            stargazers_count=int(data.get("stargazers_count") or 0),
        )

    @staticmethod
    def _to_issue(raw: dict) -> IssueItem | None:
        issue_id = raw.get("id")
        if issue_id is None:
            return None
        # Without a reliable https link we recommend nothing: no odd schemes.
        url = raw.get("html_url", "")
        if not isinstance(url, str) or not url.startswith("https://github.com/"):
            return None
        labels = [label.get("name", "") for label in raw.get("labels", [])]
        language = next((lab for lab in labels if lab.lower() in KNOWN_LANGUAGES), "")
        return IssueItem(
            issue_id=int(issue_id),
            repo_full_name=_repo_from_api_url(raw.get("repository_url", "")),
            title=raw.get("title", ""),
            url=url,
            labels=labels,
            language=language,
            comments_count=int(raw.get("comments") or 0),
            body=body_snippet(raw.get("body")),
            assignees=[a.get("login", "") for a in raw.get("assignees", [])],
            has_pull_request=raw.get("pull_request") is not None,
            created_at=raw.get("created_at"),
            updated_at=raw.get("updated_at"),
        )


class FixtureGitHubSource:
    """Read `tests/fixtures/search_issues.json` and `repo.json`. It never uses the network."""

    def __init__(self, fixtures_dir: str | Path | None = None) -> None:
        self.dir = Path(fixtures_dir or FIXTURES_DIR)

    def _read(self, name: str) -> dict:
        return json.loads((self.dir / name).read_text(encoding="utf-8"))

    async def search_issues(
        self, *, language: str | None = None, keywords: list[str] | None = None, limit: int = 30
    ) -> SearchResult:
        items = [
            item
            for raw in self._read("search_issues.json").get("items", [])
            if (item := HttpGitHubSource._to_issue(raw))
        ]
        if language:
            items = [i for i in items if i.language.lower() == language.lower()]
        if keywords:
            wanted = {k.lower() for k in keywords}
            items = [
                i
                for i in items
                if wanted & {lab.lower() for lab in i.labels}
                or any(k in i.title.lower() for k in wanted)
            ]
        return SearchResult(items=items[:limit])

    async def get_repo(self, full_name: str) -> RepoInfo | None:
        data = self._read("repo.json")
        if data.get("full_name") != full_name:
            return None
        return RepoInfo(
            full_name=data["full_name"],
            html_url=data.get("html_url", ""),
            language=data.get("language") or "",
            pushed_at=data.get("pushed_at"),
            archived=bool(data.get("archived")),
            stargazers_count=int(data.get("stargazers_count") or 0),
        )


def make_github_source(
    token: str | None = None, *, use_fixtures: bool = False, etag_store: ETagStore | None = None
) -> GitHubSource:
    """Single place to choose. The agent and the job never build clients by hand."""
    if use_fixtures:
        return FixtureGitHubSource()
    from app.core.config import get_settings

    resolved = token if token is not None else get_settings().github_token
    return HttpGitHubSource(resolved, etag_store=etag_store)


__all__ = [
    "build_query",
    "ETagStore",
    "FixtureGitHubSource",
    "GitHubError",
    "GitHubRateLimited",
    "GitHubSource",
    "HttpGitHubSource",
    "IssueItem",
    "MemoryETagStore",
    "RepoInfo",
    "SearchResult",
    "SqlETagStore",
    "make_github_source",
]
