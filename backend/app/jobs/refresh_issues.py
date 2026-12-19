"""Nightly job: refresh the Neon cache and export `frontend/public/snapshot.json`.

So the visitor sees issues at once, even during a Vercel cold start.

Usage:
    python -m app.jobs.refresh_issues [--out PATH] [--limit N] [--no-llm]

The job has its own LLM budget (`JobBudget`): it does not spend the visitors'
quota. Without a key or when the provider fails, it writes rule-based reasons.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from collections.abc import Iterable, Sequence
from pathlib import Path

from sqlmodel import Session

from app.core.budget import BudgetGuard, DailyBudgetExceeded
from app.core.config import get_settings
from app.db.engine import BACKEND_DIR, get_engine, init_db
from app.db.models import JobBudget, utcnow
from app.services.agent import explain_bilingual, rules_why
from app.services.github_client import (
    GitHubRateLimited,
    GitHubSource,
    IssueItem,
    SqlETagStore,
    make_github_source,
)
from app.services.heuristics import passes_heuristics
from app.services.issue_store import CachedIssueSource
from app.services.llm_client import LLMClient, LLMError, LLMRateLimited, make_llm_client

log = logging.getLogger(__name__)

MAX_SNAPSHOT_ISSUES = 20
SEARCH_LIMIT_PER_SEED = 8
MAX_RATE_LIMIT_RETRIES = 2
MAX_WAIT_SECONDS = 90
DEFAULT_OUT = BACKEND_DIR.parent / "frontend" / "public" / "snapshot.json"

# Fixed queries: a stable mix of popular languages for beginners.
SEED_QUERIES: tuple[tuple[str | None, tuple[str, ...]], ...] = (
    ("python", ()),
    ("javascript", ("docs",)),
    ("typescript", ()),
    ("go", ()),
    ("rust", ("docs",)),
    ("java", ()),
)


def _session_factory() -> Session:
    return Session(get_engine())


async def collect_issues(
    source: GitHubSource,
    *,
    seeds: Iterable[tuple[str | None, Sequence[str]]] = SEED_QUERIES,
    limit: int = MAX_SNAPSHOT_ISSUES,
) -> list[IssueItem]:
    """Gather issues that pass the heuristics, balanced across seeds."""
    buckets: list[list[IssueItem]] = []
    seen_ids: set[int] = set()
    for language, keywords in seeds:
        collected = None
        for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
            try:
                result = await source.search_issues(
                    language=language,
                    keywords=list(keywords) or None,
                    limit=SEARCH_LIMIT_PER_SEED,
                )
                names = list(
                    dict.fromkeys(i.repo_full_name for i in result.items if i.repo_full_name)
                )
                repos = await asyncio.gather(*(source.get_repo(name) for name in names))
                collected = (result, names, repos)
                break
            except GitHubRateLimited as exc:
                if attempt >= MAX_RATE_LIMIT_RETRIES:
                    log.warning("seed %s skipped: %s", language, exc)
                else:
                    wait = min(max(1, exc.retry_after), MAX_WAIT_SECONDS)
                    log.warning("seed %s rate limited; waiting %ss: %s", language, wait, exc)
                    await asyncio.sleep(wait)
        if collected is None:
            continue
        result, names, repos = collected
        by_name = dict(zip(names, repos, strict=False))
        bucket: list[IssueItem] = []
        for item in result.items:
            if item.issue_id in seen_ids:
                continue
            repo = by_name.get(item.repo_full_name)
            if passes_heuristics(item, repo):
                if not item.language and repo and repo.language:
                    item = item.model_copy(update={"language": repo.language})
                seen_ids.add(item.issue_id)
                bucket.append(item)
        if bucket:
            buckets.append(bucket)

    # Round-robin across seeds so early languages do not starve later ones.
    picked: list[IssueItem] = []
    depth = 0
    while len(picked) < limit:
        added = False
        for bucket in buckets:
            if depth < len(bucket):
                picked.append(bucket[depth])
                added = True
                if len(picked) >= limit:
                    return picked
        if not added:
            break
        depth += 1
    return picked


async def build_snapshot(
    source: GitHubSource,
    *,
    llm: LLMClient | None = None,
    budget: BudgetGuard | None = None,
    seeds: Iterable[tuple[str | None, Sequence[str]]] = SEED_QUERIES,
    limit: int = MAX_SNAPSHOT_ISSUES,
    use_llm: bool = True,
) -> dict:
    """Return the content of `snapshot.json` without touching the disk.

    Each recommendation carries `why` (Spanish) and `why_en` (English), so the
    static site serves both interface languages.
    """
    items = await collect_issues(source, seeds=seeds, limit=limit)
    whys: dict[int, dict[str, str]] = {}
    fallback_reason: str | None = None
    used_rules = True

    if items and use_llm and budget is not None:
        client = llm or make_llm_client()
        try:
            if budget.remaining() <= 0:
                raise DailyBudgetExceeded("no budget for the nightly snapshot")
            whys = await explain_bilingual(
                items, [], client, consume=budget.consume, refund=budget.refund
            )
            if len(whys) < len(items):
                fallback_reason = "parse_error"
            used_rules = len(whys) < len(items)
        except DailyBudgetExceeded as exc:
            log.warning("no LLM explanations in the snapshot: %s", exc)
            whys = {}
            fallback_reason = "budget"
        except LLMRateLimited as exc:
            log.warning("no LLM explanations in the snapshot: %s", exc)
            whys = {}
            fallback_reason = "rate_limit"
        except LLMError as exc:
            log.warning("no LLM explanations in the snapshot: %s", exc)
            whys = {}
            no_llm = client.name == "null" or "no llm" in str(exc).lower()
            fallback_reason = "no_llm" if no_llm else "llm_error"

    recommendations = [
        {
            "issue_id": item.issue_id,
            "title": item.title,
            "url": item.url,
            "repo_full_name": item.repo_full_name,
            "language": item.language,
            "comments_count": item.comments_count,
            "labels": item.labels,
            "why": whys.get(item.issue_id, {}).get("why") or rules_why(item, [], "es"),
            "why_en": whys.get(item.issue_id, {}).get("why_en") or rules_why(item, [], "en"),
            "from_cache": False,
        }
        for item in items
    ]
    return {
        "generated_at": utcnow().isoformat(timespec="seconds"),
        "source": "rules" if used_rules else "agent",
        "stale": used_rules,
        "fallback_reason": fallback_reason,
        "budget_left": None,
        "ip_budget_left": None,
        "recommendations": recommendations,
    }


def write_snapshot(payload: dict, path: Path | str = DEFAULT_OUT) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def main_services() -> tuple[GitHubSource, LLMClient, BudgetGuard]:
    init_db()
    source = CachedIssueSource(
        make_github_source(etag_store=SqlETagStore(_session_factory)), _session_factory
    )
    budget = BudgetGuard(
        _session_factory, limit=get_settings().snapshot_llm_budget, table=JobBudget
    )
    return source, make_llm_client(), budget


async def main_async(
    out: Path | str = DEFAULT_OUT,
    *,
    limit: int = MAX_SNAPSHOT_ISSUES,
    use_llm: bool = True,
) -> dict:
    source, llm, budget = main_services()
    payload = await build_snapshot(source, llm=llm, budget=budget, limit=limit, use_llm=use_llm)
    target = write_snapshot(payload, out)
    log.info("snapshot with %s issues in %s", len(payload["recommendations"]), target)
    return payload


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Refresh issues and write snapshot.json")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="snapshot path")
    parser.add_argument("--limit", type=int, default=MAX_SNAPSHOT_ISSUES)
    parser.add_argument("--no-llm", action="store_true", help="rule-based reasons only")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(main_async(args.out, limit=args.limit, use_llm=not args.no_llm))


if __name__ == "__main__":
    main()
