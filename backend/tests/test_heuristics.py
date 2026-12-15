from datetime import datetime, timezone

from app.services.github_client import IssueItem, RepoInfo
from app.services.heuristics import (
    body_snippet,
    has_no_pull_request,
    is_low_complexity,
    is_unassigned,
    passes_heuristics,
    repo_is_alive,
)

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def make_issue(**overrides) -> IssueItem:
    data = {
        "issue_id": 1,
        "repo_full_name": "example/repo",
        "title": "Add tests",
        "url": "https://github.com/example/repo/issues/1",
        "comments_count": 3,
    }
    data.update(overrides)
    return IssueItem(**data)


def make_repo(**overrides) -> RepoInfo:
    data = {"full_name": "example/repo", "pushed_at": "2026-12-01T08:00:00Z"}
    data.update(overrides)
    return RepoInfo(**data)


def test_body_snippet_truncates_to_1500() -> None:
    assert len(body_snippet("x" * 4000)) == 1500
    assert body_snippet("  hola  ") == "hola"
    assert body_snippet(None) == ""


def test_is_unassigned() -> None:
    assert is_unassigned(make_issue()) is True
    assert is_unassigned(make_issue(assignees=["dev"])) is False


def test_has_no_pull_request() -> None:
    assert has_no_pull_request(make_issue()) is True
    assert has_no_pull_request(make_issue(has_pull_request=True)) is False


def test_is_low_complexity() -> None:
    assert is_low_complexity(make_issue(comments_count=10)) is True
    assert is_low_complexity(make_issue(comments_count=11)) is False


def test_repo_is_alive_only_with_recent_push() -> None:
    assert repo_is_alive(make_repo(), now=NOW) is True
    assert repo_is_alive(make_repo(pushed_at="2026-08-01T00:00:00Z"), now=NOW) is False
    assert repo_is_alive(make_repo(archived=True), now=NOW) is False
    assert repo_is_alive(None, now=NOW) is False


def test_passes_heuristics_good_issue() -> None:
    assert passes_heuristics(make_issue(), make_repo(), now=NOW) is True


def test_passes_heuristics_rejects_each_signal() -> None:
    repo = make_repo()
    assert passes_heuristics(make_issue(assignees=["dev"]), repo, now=NOW) is False
    assert passes_heuristics(make_issue(has_pull_request=True), repo, now=NOW) is False
    assert passes_heuristics(make_issue(comments_count=25), repo, now=NOW) is False
    assert passes_heuristics(make_issue(), None, now=NOW) is False
