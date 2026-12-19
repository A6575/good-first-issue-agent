"""SQLModel tables. See SPEC.md section 4."""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, Column
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    """Timezone-aware UTC: SQLModel 0.0.50 requires aware datetimes."""
    return datetime.now(UTC)


class IssueCache(SQLModel, table=True):
    # One row per (query, issue): the same issue can appear in many searches
    # and every query keeps its own set.
    cache_key: str = Field(primary_key=True)  # f"{query_key}:{issue_id}"
    # GitHub IDs are larger than a 32-bit INTEGER: use BIGINT.
    issue_id: int = Field(sa_column=Column(BigInteger, index=True, nullable=False))
    # Signature of the search that found the issue: lets us reuse results per query.
    query_key: str = Field(default="", index=True)
    repo_full_name: str = Field(index=True)
    title: str
    url: str
    language: str = Field(index=True, default="")
    labels: str = Field(default="[]")  # JSON list
    comments_count: int = 0
    body_snippet: str = ""  # cut to 1500 characters
    etag: str | None = None
    updated_at: datetime = Field(default_factory=utcnow)
    fetched_at: datetime = Field(default_factory=utcnow)


class ExplanationCache(SQLModel, table=True):
    cache_key: str = Field(primary_key=True)  # sha256(f"{issue_id}:{skills_hash}:{locale}")
    issue_id: int = Field(sa_column=Column(BigInteger, index=True, nullable=False))
    skills_hash: str
    explanation: str
    created_at: datetime = Field(default_factory=utcnow)


class RankingCache(SQLModel, table=True):
    """Ordered picks for one (skills, locale, limit, candidate pool).

    The pool ids are part of `cache_key`: if GitHub returns other candidates,
    the row is a miss and the agent ranks again.
    """

    cache_key: str = Field(primary_key=True)  # sha256(f"{skills_hash}:{locale}:{limit}:{pool}")
    payload: str  # JSON list of {"issue_id": int, "why": str}, best first
    created_at: datetime = Field(default_factory=utcnow)


class DailyBudget(SQLModel, table=True):
    date_utc: str = Field(primary_key=True)  # "YYYY-MM-DD"
    llm_calls: int = 0


class JobBudget(SQLModel, table=True):
    """Daily LLM cap for the nightly job. Separate from the live visitors' cap."""

    date_utc: str = Field(primary_key=True)  # "YYYY-MM-DD"
    llm_calls: int = 0


class IpDailyUsage(SQLModel, table=True):
    """Searches per IP and day. The IP is never stored in clear text, only its hash."""

    ip_hash: str = Field(primary_key=True)
    date_utc: str = Field(primary_key=True)  # "YYYY-MM-DD"
    requests_count: int = 0


class HttpETag(SQLModel, table=True):
    """ETag per GitHub URL: allows 304 responses without spending quota."""

    url: str = Field(primary_key=True)
    etag: str
    fetched_at: datetime = Field(default_factory=utcnow)


class RepoCache(SQLModel, table=True):
    """Cached repository metadata so cold starts avoid redundant GitHub calls."""

    full_name: str = Field(primary_key=True)
    html_url: str = ""
    language: str = ""
    pushed_at: datetime | None = None
    archived: bool = False
    stargazers_count: int = 0
    fetched_at: datetime = Field(default_factory=utcnow)
