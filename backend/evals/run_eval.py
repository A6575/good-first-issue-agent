"""Offline mini-eval: does the LLM ranking beat the deterministic order?

It uses fixed cases (`cases.json`) with hand-graded candidates, so it needs no
database and no GitHub calls. Only the LLM call (if enabled) uses the network.

Run from `backend/`:
    .venv/Scripts/python -m evals.run_eval            # needs GEMINI_API_KEY
    .venv/Scripts/python -m evals.run_eval --no-llm   # baseline only
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import time
from pathlib import Path
from typing import Any

from app.services.agent import explain_with_agent, normalize_skills
from app.services.github_client import IssueItem
from app.services.llm_client import LLMError, make_llm_client

CASES_PATH = Path(__file__).with_name("cases.json")


def _load_cases(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def _items(case: dict[str, Any]) -> list[IssueItem]:
    return [
        IssueItem(
            issue_id=int(candidate["issue_id"]),
            repo_full_name=candidate["repo_full_name"],
            title=candidate["title"],
            url=f"https://github.com/{candidate['repo_full_name']}/issues/{candidate['issue_id']}",
            labels=candidate.get("labels", []),
            comments_count=candidate.get("comments_count", 0),
            body=candidate.get("body", ""),
        )
        for candidate in case["candidates"]
    ]


def _dcg(grades: list[int]) -> float:
    return sum((2**grade - 1) / math.log2(pos + 2) for pos, grade in enumerate(grades))


def _ndcg(ranked_ids: list[int], grades: dict[int, int], k: int) -> float:
    ideal = _dcg(sorted(grades.values(), reverse=True)[:k])
    if ideal == 0:
        return 0.0
    return _dcg([grades.get(issue_id, 0) for issue_id in ranked_ids[:k]]) / ideal


def _grounded(ranking: list[tuple[IssueItem, str]], skills: list[str]) -> bool:
    """True when every reason mentions a skill, a label or a title word."""
    for item, why in ranking:
        text = why.lower()
        hints = {skill for skill in skills}
        hints |= {label.lower() for label in item.labels}
        hints |= {word for word in re.split(r"\W+", item.title.lower()) if len(word) > 3}
        if not any(hint and hint in text for hint in hints):
            return False
    return True


def _print_table(rows: list[dict[str, Any]], use_llm: bool) -> None:
    if use_llm:
        print(
            "| case | base NDCG@k | LLM NDCG@k | delta | gaps | ids ok | grounded "
            "| ms | in/out tokens |"
        )
        print("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    else:
        print("| case | base NDCG@k |")
        print("| --- | --- |")
    for row in rows:
        if not use_llm:
            print(f"| {row['id']} | {row['baseline']:.2f} |")
            continue
        if row["llm"] is None:
            print(
                f"| {row['id']} | {row['baseline']:.2f} | error | - | - | - | - | - "
                f"| {row['error']} |"
            )
            continue
        delta = row["llm"] - row["baseline"]
        print(
            f"| {row['id']} | {row['baseline']:.2f} | {row['llm']:.2f} | {delta:+.2f} "
            f"| {'yes' if row['gaps'] else 'no'} | {'yes' if row['valid_ids'] else 'no'} "
            f"| {'yes' if row['grounded'] else 'no'} | {row['ms']} "
            f"| {row['tokens_in']}/{row['tokens_out']} |"
        )


def _print_summary(rows: list[dict[str, Any]], totals: dict[str, int], use_llm: bool) -> None:
    mean_base = sum(row["baseline"] for row in rows) / len(rows)
    print(f"\nCases: {len(rows)} · baseline mean NDCG@k: {mean_base:.3f}")
    if not use_llm:
        return
    scored = [row for row in rows if row["llm"] is not None]
    errors = len(rows) - len(scored)
    if not scored:
        print(f"LLM: 0 cases scored ({errors} errors)")
        return
    mean_llm = sum(row["llm"] for row in scored) / len(scored)
    wins = sum(1 for row in scored if row["llm"] > row["baseline"])
    ties = sum(1 for row in scored if row["llm"] == row["baseline"])
    gaps = sum(1 for row in scored if row["gaps"])
    invalid = sum(1 for row in scored if not row["valid_ids"])
    grounded = sum(1 for row in scored if row["grounded"])
    mean_ms = sum(row["ms"] for row in scored) / len(scored)
    print(f"LLM: {len(scored)} cases scored ({errors} errors) · mean NDCG@k: {mean_llm:.3f}")
    print(f"Ranking vs baseline: {wins} better, {ties} equal, {len(scored) - wins - ties} worse")
    print(
        f"Reply without gaps: {len(scored) - gaps}/{len(scored)} · "
        f"only valid ids: {len(scored) - invalid}/{len(scored)} · "
        f"grounded reasons: {grounded}/{len(scored)}"
    )
    print(
        f"Latency mean: {mean_ms:.0f} ms · tokens in/out: "
        f"{totals['tokens_in']}/{totals['tokens_out']}"
    )


async def run(cases: list[dict[str, Any]], llm, *, use_llm: bool) -> int:
    rows: list[dict[str, Any]] = []
    totals = {"tokens_in": 0, "tokens_out": 0}
    for case in cases:
        items = _items(case)
        grades = {
            int(candidate["issue_id"]): int(candidate["grade"])
            for candidate in case["candidates"]
        }
        skills = normalize_skills(case["skills"])
        limit = int(case.get("limit", 3))
        baseline = [item.issue_id for item in items[:limit]]
        row: dict[str, Any] = {
            "id": case["id"],
            "baseline": _ndcg(baseline, grades, limit),
            "llm": None,
            "gaps": None,
            "valid_ids": None,
            "grounded": None,
            "ms": None,
            "tokens_in": 0,
            "tokens_out": 0,
        }
        if use_llm:
            usage: dict[str, Any] = {}
            started = time.perf_counter()
            try:
                ranking, reason = await explain_with_agent(
                    items, skills, llm, "es", limit=limit, usage_out=usage
                )
            except LLMError as exc:
                row["error"] = str(exc)[:120]
            else:
                ranked_ids = [item.issue_id for item, _ in ranking]
                row["llm"] = _ndcg(ranked_ids, grades, limit)
                row["gaps"] = reason is not None
                row["valid_ids"] = all(i in grades for i in ranked_ids) and len(
                    set(ranked_ids)
                ) == len(ranked_ids)
                row["grounded"] = _grounded(ranking, skills)
                row["ms"] = int((time.perf_counter() - started) * 1000)
                row["tokens_in"] = int(usage.get("inputTokens", 0) or 0)
                row["tokens_out"] = int(usage.get("outputTokens", 0) or 0)
            totals["tokens_in"] += row["tokens_in"]
            totals["tokens_out"] += row["tokens_out"]
        rows.append(row)
    _print_table(rows, use_llm)
    _print_summary(rows, totals, use_llm)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", default=str(CASES_PATH), help="JSON file with the cases")
    parser.add_argument("--no-llm", action="store_true", help="deterministic baseline only")
    args = parser.parse_args(argv)
    cases = _load_cases(Path(args.cases))
    llm = None if args.no_llm else make_llm_client()
    use_llm = llm is not None and getattr(llm, "name", "null") != "null"
    if llm is not None and not use_llm:
        print("No LLM configured (set GEMINI_API_KEY or OPENROUTER_API_KEY): baseline only.")
    return asyncio.run(run(cases, llm, use_llm=use_llm))


if __name__ == "__main__":
    raise SystemExit(main())
