"""Cliente de GitHub con PAT, ETag/304 y recorte de payload.

Dos implementaciones del mismo Protocol `GitHubSource`:
* `HttpGitHubSource`  → red real, con `If-None-Match`.
* `FixtureGitHubSource` → archivos JSON locales, sin red (tests y demos).

`ETagStore` también es un Protocol: memoria para tests, tabla `HttpETag` en producción.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.services.heuristics import body_snippet
from app.db.models import HttpETag

GITHUB_API = "https://api.github.com"
FIXTURES_DIR = Path(__file__).resolve().parent.parent.parent / "tests" / "fixtures"

# La Search API no devuelve el lenguaje del repo. Muchos repos lo ponen como label.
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
    """Error de GitHub que no se debe convertir en un 500."""


class GitHubRateLimited(GitHubError):
    """403 por límite de peticiones (search: 30/min)."""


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
    """Persiste los ETag en la tabla `HttpETag`.

    El driver es sincrónico, así que se ejecuta en un hilo aparte.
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
    """Arma la consulta de la Search API.

    El lenguaje va como calificador `language:` (GitHub lo aplica al repo) y los
    temas como OR entre comillas dentro de título y cuerpo. Sin `sort`, GitHub
    ordena por relevancia, que es lo que queremos.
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
        # Algunos nombres de Linguist llevan espacios ("Visual Basic .NET").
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
        """Devuelve (json, not_modified). Un 304 no cuenta contra la cuota."""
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
            raise GitHubRateLimited("GitHub devolvió 403: límite de peticiones alcanzado")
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
                # El 304 confirma que no cambió, pero igual necesitamos el payload.
                data, _ = await self._get_json(client, path, use_etag=False)

        if data is None:
            return None
        return RepoInfo(
            full_name=data.get("full_name", full_name),
            html_url=data.get("html_url", ""),
            pushed_at=data.get("pushed_at"),
            archived=bool(data.get("archived")),
            stargazers_count=int(data.get("stargazers_count") or 0),
        )

    @staticmethod
    def _to_issue(raw: dict) -> IssueItem | None:
        issue_id = raw.get("id")
        if issue_id is None:
            return None
        # Sin un enlace https fiable no se recomienda nada: evita esquemas raros.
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
    """Lee `tests/fixtures/search_issues.json` y `repo.json`. Nunca usa la red."""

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
            pushed_at=data.get("pushed_at"),
            archived=bool(data.get("archived")),
            stargazers_count=int(data.get("stargazers_count") or 0),
        )


def make_github_source(
    token: str | None = None, *, use_fixtures: bool = False, etag_store: ETagStore | None = None
) -> GitHubSource:
    """Punto único de elección. El agente y el job nunca construyen clientes a mano."""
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
