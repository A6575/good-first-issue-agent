"""Conexión a la base de datos.

Patrón Strategy: `PostgresBackend` si hay `DATABASE_URL`, `SqliteBackend` si no.
Ningún otro módulo debe saber qué motor hay detrás.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app.db import models  # noqa: F401  (registra las tablas en SQLModel.metadata)
from app.core.config import get_settings

log = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent  # app/db/engine.py


class DatabaseBackend(Protocol):
    name: str
    url: str

    def engine_kwargs(self) -> dict: ...


class SqliteBackend:
    name = "sqlite"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    @property
    def url(self) -> str:
        # sqlite:///C:/ruta/dev.db en Windows, sqlite:////home/x/dev.db en Linux.
        return f"sqlite:///{self.path.as_posix()}"

    def engine_kwargs(self) -> dict:
        return {"connect_args": {"check_same_thread": False}}


class PostgresBackend:
    name = "postgres"

    def __init__(self, url: str) -> None:
        self.url = self.normalize(url)

    @staticmethod
    def normalize(url: str) -> str:
        if url.startswith("postgresql+psycopg://"):
            return url
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        raise ValueError("DATABASE_URL debe empezar por postgresql:// o postgres://")

    def engine_kwargs(self) -> dict:
        # Neon cierra conexiones inactivas: reciclar y probar antes de usar.
        return {"pool_pre_ping": True, "pool_size": 2, "max_overflow": 0, "pool_recycle": 300}


def choose_backend(
    database_url: str | None = None, sqlite_path: str | Path | None = None
) -> DatabaseBackend:
    settings = get_settings()
    url = (database_url if database_url is not None else settings.database_url).strip()
    if url:
        return PostgresBackend(url)

    path = Path(sqlite_path or settings.sqlite_fallback_path)
    if not path.is_absolute():
        path = BACKEND_DIR / path
    log.warning("DATABASE_URL vacío: usando SQLite en %s (solo desarrollo)", path)
    return SqliteBackend(path)


def create_engine_for(backend: DatabaseBackend) -> Engine:
    return create_engine(backend.url, echo=False, future=True, **backend.engine_kwargs())


_ENGINE: Engine | None = None


def get_engine() -> Engine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = create_engine_for(choose_backend())
    return _ENGINE


def reset_engine() -> None:
    """Solo para tests: olvida el engine cacheado."""
    global _ENGINE
    if _ENGINE is not None:
        _ENGINE.dispose()
    _ENGINE = None


def init_db(engine: Engine | None = None) -> None:
    SQLModel.metadata.create_all(engine or get_engine())


@contextmanager
def session_scope(engine: Engine | None = None) -> Iterator[Session]:
    with Session(engine or get_engine()) as session:
        yield session


def get_session() -> Iterator[Session]:
    """Dependencia de FastAPI."""
    with session_scope() as session:
        yield session
