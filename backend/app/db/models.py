"""Tablas SQLModel. Ver SPEC.md §4."""

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Column
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    """UTC con zona horaria: SQLModel 0.0.50 exige datetime aware."""
    return datetime.now(timezone.utc)


class IssueCache(SQLModel, table=True):
    # Una fila por (consulta, issue): el mismo issue puede salir en varias búsquedas
    # y cada consulta guarda su propio conjunto.
    cache_key: str = Field(primary_key=True)  # f"{query_key}:{issue_id}"
    # Los IDs de GitHub superan el rango de INTEGER (32 bits): hace falta BIGINT.
    issue_id: int = Field(sa_column=Column(BigInteger, index=True, nullable=False))
    # Firma de la búsqueda que trajo el issue: permite reutilizar resultados por consulta.
    query_key: str = Field(default="", index=True)
    repo_full_name: str = Field(index=True)
    title: str
    url: str
    language: str = Field(index=True, default="")
    labels: str = Field(default="[]")  # lista JSON
    comments_count: int = 0
    body_snippet: str = ""  # recortado a 1500 caracteres
    etag: str | None = None
    updated_at: datetime = Field(default_factory=utcnow)
    fetched_at: datetime = Field(default_factory=utcnow)


class ExplanationCache(SQLModel, table=True):
    cache_key: str = Field(primary_key=True)  # sha256(f"{issue_id}:{skills_hash}")
    issue_id: int = Field(sa_column=Column(BigInteger, index=True, nullable=False))
    skills_hash: str
    explanation: str
    created_at: datetime = Field(default_factory=utcnow)


class DailyBudget(SQLModel, table=True):
    date_utc: str = Field(primary_key=True)  # "YYYY-MM-DD"
    llm_calls: int = 0


class JobBudget(SQLModel, table=True):
    """Tope diario de LLM del job nocturno. Separado del de los visitantes."""

    date_utc: str = Field(primary_key=True)  # "YYYY-MM-DD"
    llm_calls: int = 0


class IpDailyUsage(SQLModel, table=True):
    """Búsquedas por IP y día. La IP nunca se guarda en claro, solo su hash."""

    ip_hash: str = Field(primary_key=True)
    date_utc: str = Field(primary_key=True)  # "YYYY-MM-DD"
    requests_count: int = 0


class HttpETag(SQLModel, table=True):
    """ETag por URL de GitHub: permite respuestas 304 sin consumir cuota."""

    url: str = Field(primary_key=True)
    etag: str
    fetched_at: datetime = Field(default_factory=utcnow)
