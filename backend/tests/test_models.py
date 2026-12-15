from pathlib import Path

from sqlmodel import Session, select

from app.db.engine import PostgresBackend, SqliteBackend, choose_backend, create_engine_for, init_db
from app.db.models import DailyBudget, ExplanationCache, HttpETag, IssueCache


def test_choose_backend_uses_sqlite_without_database_url(tmp_path: Path) -> None:
    backend = choose_backend(database_url="", sqlite_path=tmp_path / "dev.db")
    assert isinstance(backend, SqliteBackend)
    assert backend.url.startswith("sqlite:///")


def test_choose_backend_normalizes_postgres_url() -> None:
    backend = choose_backend("postgres://user:pw@host/db?sslmode=require", sqlite_path="x.db")
    assert isinstance(backend, PostgresBackend)
    assert backend.url.startswith("postgresql+psycopg://")
    assert backend.url.endswith("?sslmode=require")


def test_tables_roundtrip_on_sqlite(tmp_path: Path) -> None:
    engine = create_engine_for(SqliteBackend(tmp_path / "test.db"))
    init_db(engine)

    with Session(engine) as session:
        session.add(
            IssueCache(
                cache_key="q:1",
                issue_id=1,
                repo_full_name="example/repo",
                title="Fix docs",
                url="https://github.com/example/repo/issues/1",
                language="python",
            )
        )
        session.add(
            ExplanationCache(cache_key="abc", issue_id=1, skills_hash="h", explanation="ok")
        )
        session.add(DailyBudget(date_utc="2026-12-13", llm_calls=3))
        session.add(HttpETag(url="https://api.github.com/search/issues", etag='"etag"'))
        session.commit()

        assert session.get(IssueCache, "q:1").title == "Fix docs"
        assert session.exec(select(ExplanationCache)).one().issue_id == 1
        assert session.get(DailyBudget, "2026-12-13").llm_calls == 3
        assert session.exec(select(HttpETag)).one().etag == '"etag"'
