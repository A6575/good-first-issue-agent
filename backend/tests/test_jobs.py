import json

import pytest
from sqlmodel import Session

from app.core.budget import BudgetGuard
from app.db.engine import SqliteBackend, create_engine_for, init_db
from app.db.models import JobBudget
from app.jobs.refresh_issues import build_snapshot, collect_issues, write_snapshot
from app.services import agent as agent_module
from app.services.agent import BilingualReason, BilingualReasons, explain_bilingual
from app.services.github_client import FixtureGitHubSource, IssueItem
from app.services.llm_client import NullClient

SEEDS = ((None, ()),)


@pytest.fixture
def budget(tmp_path) -> BudgetGuard:
    engine = create_engine_for(SqliteBackend(tmp_path / "jobs.db"))
    init_db(engine)
    return BudgetGuard(lambda: Session(engine), limit=5, table=JobBudget)


@pytest.mark.asyncio
async def test_collect_keeps_only_issues_that_pass_heuristics() -> None:
    items = await collect_issues(FixtureGitHubSource(), seeds=SEEDS, limit=10)

    assert [item.issue_id for item in items] == [900001]


@pytest.mark.asyncio
async def test_snapshot_uses_rules_when_the_llm_fails(budget: BudgetGuard) -> None:
    payload = await build_snapshot(
        FixtureGitHubSource(), llm=NullClient(), budget=budget, seeds=SEEDS
    )

    assert payload["source"] == "rules"
    assert payload["stale"] is True
    assert payload["generated_at"]
    first = payload["recommendations"][0]
    assert first["issue_id"] == 900001
    assert "sin responsable" in first["why"]


@pytest.mark.asyncio
async def test_snapshot_can_skip_the_llm_entirely(budget: BudgetGuard) -> None:
    payload = await build_snapshot(
        FixtureGitHubSource(), budget=budget, seeds=SEEDS, use_llm=False
    )

    assert budget.used() == 0
    assert payload["recommendations"][0]["url"].startswith("https://github.com/")


@pytest.mark.asyncio
async def test_write_snapshot_creates_the_folder(tmp_path, budget: BudgetGuard) -> None:
    payload = await build_snapshot(
        FixtureGitHubSource(), budget=budget, seeds=SEEDS, use_llm=False
    )

    target = write_snapshot(payload, tmp_path / "public" / "snapshot.json")

    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["recommendations"][0]["issue_id"] == 900001
    assert not data["recommendations"][0]["from_cache"]


@pytest.mark.asyncio
async def test_bilingual_batches_charge_one_call_per_batch(
    budget: BudgetGuard, monkeypatch
) -> None:
    prompts: list[str] = []

    async def fake_call(prompt: str, output_model, *, usage_out=None):
        prompts.append(prompt)
        ids = [1, 2, 3, 4] if len(prompts) == 1 else [5]
        return BilingualReasons(
            recommendations=[
                BilingualReason(issue_id=i, why="es", why_en="en") for i in ids
            ]
        )

    monkeypatch.setattr(agent_module, "_call_agent", fake_call)
    items = [
        IssueItem(
            issue_id=i,
            repo_full_name="r/r",
            title=f"issue {i}",
            url=f"https://github.com/r/r/issues/{i}",
        )
        for i in range(1, 6)
    ]

    class FakeLLM:
        name = "gemini"

    whys = await explain_bilingual(items, [], FakeLLM(), consume=budget.consume)

    assert len(prompts) == 2
    assert len(whys) == 5
    assert budget.used() == 2


@pytest.mark.asyncio
async def test_collect_issues_balances_seeds_round_robin() -> None:
    from datetime import UTC, datetime

    from app.services.github_client import RepoInfo, SearchResult

    class MultiSeedSource:
        async def search_issues(self, *, language=None, keywords=None, limit=30):
            base = 100 if language == "python" else 200
            return SearchResult(
                items=[
                    IssueItem(
                        issue_id=base + i,
                        repo_full_name=f"org/{language}",
                        title=f"{language} issue {i}",
                        url=f"https://github.com/org/{language}/issues/{i}",
                    )
                    for i in range(4)
                ]
            )

        async def get_repo(self, full_name):
            lang = full_name.split("/")[-1]
            return RepoInfo(
                full_name=full_name,
                language=lang,
                pushed_at=datetime.now(UTC),
                archived=False,
            )

    items = await collect_issues(
        MultiSeedSource(), seeds=(("python", ()), ("go", ())), limit=4
    )

    assert [i.issue_id for i in items] == [100, 200, 101, 201]
    assert [i.language for i in items] == ["python", "go", "python", "go"]
