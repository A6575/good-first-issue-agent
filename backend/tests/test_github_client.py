import json
from pathlib import Path

import httpx
import pytest

from app.services.github_client import (
    FixtureGitHubSource,
    GitHubError,
    GitHubRateLimited,
    HttpGitHubSource,
    MemoryETagStore,
    build_query,
)

FIXTURES = Path(__file__).parent / "fixtures"
SEARCH_JSON = (FIXTURES / "search_issues.json").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_fixture_source_parses_items() -> None:
    result = await FixtureGitHubSource().search_issues()
    assert len(result.items) == 4
    assert result.items[0].repo_full_name == "example/fastapi-kit"
    assert result.items[0].language == ""


@pytest.mark.asyncio
async def test_fixture_source_filters_by_language() -> None:
    result = await FixtureGitHubSource().search_issues(language="python")
    assert [item.issue_id for item in result.items] == [900002, 900004]


@pytest.mark.asyncio
async def test_fixture_source_returns_repo_only_when_name_matches() -> None:
    source = FixtureGitHubSource()
    assert (await source.get_repo("example/fastapi-kit")).stargazers_count == 4200
    assert await source.get_repo("other/repo") is None


@pytest.mark.asyncio
async def test_http_source_sends_token_and_truncates_body() -> None:
    seen: list[httpx.Request] = []

    payload = json.loads(SEARCH_JSON)
    payload["items"][0]["body"] = "x" * 4000

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json=payload,
            headers={"ETag": '"v1"', "X-RateLimit-Remaining": "4999"},
        )

    source = HttpGitHubSource("tok", transport=httpx.MockTransport(handler))
    result = await source.search_issues(language="python", limit=10)

    assert len(result.items) == 4
    assert len(result.items[0].body) == 1500
    assert result.items[1].language == "python"
    assert result.not_modified is False
    assert source.rate_limit_remaining == 4999
    assert seen[0].headers["Authorization"] == "Bearer tok"
    assert "language:python" in seen[0].url.params["q"]
    assert seen[0].url.params["per_page"] == "10"
    assert "sort" not in seen[0].url.params  # sin sort, GitHub ordena por relevancia


def test_build_query_puts_language_and_topics() -> None:
    query = build_query("typescript", ["react", "docs"])

    assert 'label:"good first issue"' in query
    assert "language:typescript" in query
    assert '("react" OR "docs") in:title,body' in query


def test_build_query_without_topics_has_no_topic_clause() -> None:
    query = build_query(None, None)

    assert "in:title,body" not in query
    assert "language:" not in query


def test_build_query_caps_terms() -> None:
    query = build_query("go", [f"t{i}" for i in range(9)])

    assert query.count(" OR ") == 4


@pytest.mark.asyncio
async def test_http_source_maps_rate_limit_to_domain_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"message": "You have exceeded a secondary rate limit."})

    source = HttpGitHubSource("tok", transport=httpx.MockTransport(handler))
    with pytest.raises(GitHubRateLimited):
        await source.search_issues()


@pytest.mark.asyncio
async def test_http_source_maps_server_error_to_domain_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "boom"})

    source = HttpGitHubSource("tok", transport=httpx.MockTransport(handler))
    with pytest.raises(GitHubError):
        await source.search_issues()


@pytest.mark.asyncio
async def test_get_repo_refetches_after_304() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("If-None-Match"):
            return httpx.Response(304)
        return httpx.Response(
            200,
            json={"full_name": "fastapi/fastapi", "stargazers_count": 10, "pushed_at": None},
            headers={"ETag": '"repo-v1"'},
        )

    store = MemoryETagStore()
    await store.set("https://api.github.com/repos/fastapi/fastapi", '"repo-v1"')
    source = HttpGitHubSource("tok", transport=httpx.MockTransport(handler), etag_store=store)

    repo = await source.get_repo("fastapi/fastapi")

    assert repo is not None and repo.full_name == "fastapi/fastapi"
    assert seen[0].headers["If-None-Match"] == '"repo-v1"'
    assert "If-None-Match" not in seen[1].headers


@pytest.mark.asyncio
async def test_http_source_uses_etag_and_accepts_304() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("If-None-Match") == '"v1"':
            return httpx.Response(304, headers={"ETag": '"v1"'})
        return httpx.Response(200, json=json.loads(SEARCH_JSON), headers={"ETag": '"v1"'})

    store = MemoryETagStore()
    source = HttpGitHubSource("tok", transport=httpx.MockTransport(handler), etag_store=store)

    first = await source.search_issues()
    second = await source.search_issues()

    assert len(first.items) == 4
    assert second.items == []
    assert second.not_modified is True
    assert "If-None-Match" not in seen[0].headers
    assert seen[1].headers["If-None-Match"] == '"v1"'
    assert await store.get(str(seen[1].url)) == '"v1"'
