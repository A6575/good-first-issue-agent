import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import main
from app.services.agent import (
    RecommendRequest,
    Services,
    normalize_skills,
    recommend,
    skills_hash,
    topics_from_skills,
)
from app.core.budget import BudgetGuard, IpDailyGuard, IpRateLimiter
from app.db.engine import SqliteBackend, create_engine_for, init_db
from app.services.github_client import FixtureGitHubSource, GitHubRateLimited
from app.services.llm_client import NullClient


@pytest.fixture
def services(tmp_path):
    engine = create_engine_for(SqliteBackend(tmp_path / "api.db"))
    init_db(engine)
    factory = lambda: Session(engine)  # noqa: E731
    return Services(
        source=FixtureGitHubSource(),
        session_factory=factory,
        budget=BudgetGuard(factory, limit=5),
        llm=NullClient(),
        limiter=IpRateLimiter(max_requests=100),
        ip_daily=IpDailyGuard(factory, limit=2),
    )


def test_normalize_skills_is_sorted_and_lowercase() -> None:
    assert normalize_skills("Sé FastAPI y Python") == ["fastapi", "python"]
    assert normalize_skills("C++, Python!") == ["c++", "python"]


def test_topics_drop_stopwords_and_language() -> None:
    skills = normalize_skills("typescript, react, arreglar un bug")

    assert topics_from_skills(skills, "typescript") == ["bug", "react"]


def test_skills_hash_is_stable() -> None:
    assert skills_hash(["fastapi", "python"]) == skills_hash(["fastapi", "python"])
    assert skills_hash(["python"]) != skills_hash(["fastapi"])


@pytest.mark.asyncio
async def test_recommend_falls_back_to_rules_without_llm(services: Services) -> None:
    response = await recommend(RecommendRequest(skills="Sé Python y FastAPI"), services)

    assert response.source == "rules"
    assert response.stale is True
    assert response.budget_left == 5
    assert [r.issue_id for r in response.recommendations] == [900001]
    assert "sin responsable" in response.recommendations[0].why


@pytest.mark.asyncio
async def test_recommend_skips_issues_that_fail_heuristics(services: Services) -> None:
    response = await recommend(RecommendRequest(skills="python", limit=5), services)
    ids = {r.issue_id for r in response.recommendations}

    assert 900002 not in ids  # tiene assignee
    assert 900003 not in ids  # es un pull request
    assert 900004 not in ids  # 25 comentarios


def test_health_endpoint_reports_budget(services: Services) -> None:
    main.configure_services(services)
    client = TestClient(main.app)

    body = client.get("/api/health").json()

    assert body["status"] == "ok"
    assert body["budget_left"] == 5
    assert body["ip_budget_left"] == 2


def test_recommend_endpoint_returns_rules(services: Services) -> None:
    main.configure_services(services)
    client = TestClient(main.app)

    response = client.post("/api/recommend", json={"skills": "Sé Python y FastAPI"})

    assert response.status_code == 200
    body = response.json()
    assert body["stale"] is True
    assert body["recommendations"][0]["issue_id"] == 900001
    assert body["recommendations"][0]["url"].startswith("https://github.com/")


class BrokenSource:
    async def search_issues(self, **kwargs):
        raise GitHubRateLimited("GitHub devolvió 403: límite de peticiones alcanzado")

    async def get_repo(self, full_name):
        return None


def test_github_rate_limit_returns_503(services: Services) -> None:
    main.configure_services(services.model_copy(update={"source": BrokenSource()}))
    client = TestClient(main.app)

    response = client.post("/api/recommend", json={"skills": "python"})

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "60"
    assert "GitHub" in response.json()["detail"]


def test_recommend_endpoint_reports_ip_budget_left(services: Services) -> None:
    main.configure_services(services)
    client = TestClient(main.app)

    body = client.post("/api/recommend", json={"skills": "python"}).json()

    assert body["ip_budget_left"] == 1


def test_recommend_endpoint_daily_limit_returns_429(services: Services) -> None:
    main.configure_services(services)
    client = TestClient(main.app)

    assert client.post("/api/recommend", json={"skills": "python"}).status_code == 200
    assert client.post("/api/recommend", json={"skills": "python"}).status_code == 200
    response = client.post("/api/recommend", json={"skills": "python"})

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert "diario" in response.json()["detail"]


def test_failed_search_returns_the_ip_budget(services: Services) -> None:
    main.configure_services(services.model_copy(update={"source": BrokenSource()}))
    client = TestClient(main.app)

    assert client.post("/api/recommend", json={"skills": "python"}).status_code == 503
    assert client.get("/api/health").json()["ip_budget_left"] == 2


def test_recommend_endpoint_validates_payload(services: Services) -> None:
    main.configure_services(services)
    client = TestClient(main.app)

    assert client.post("/api/recommend", json={"skills": ""}).status_code == 422
