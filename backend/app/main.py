"""API FastAPI: solo JSON. El frontend vive en frontend/ (Astro + GitHub Pages)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session

from app.agent import RecommendRequest, RecommendResponse, Services, recommend
from app.budget import BudgetGuard, IpRateLimiter
from app.config import get_settings
from app.db import get_engine, init_db
from app.github_client import GitHubError, SqlETagStore, make_github_source
from app.issue_store import CachedIssueSource
from app.llm_client import make_llm_client


def _session_factory() -> Session:
    return Session(get_engine())


def build_services() -> Services:
    init_db()
    source = CachedIssueSource(
        make_github_source(etag_store=SqlETagStore(_session_factory)), _session_factory
    )
    return Services(
        source=source,
        session_factory=_session_factory,
        budget=BudgetGuard(_session_factory),
        llm=make_llm_client(),
        limiter=IpRateLimiter(max_requests=5, window_seconds=60),
    )


_SERVICES: Services | None = None


def configure_services(services: Services | None) -> None:
    """Solo para tests: inyecta dependencias propias (o vuelve a las reales)."""
    global _SERVICES
    _SERVICES = services


def services() -> Services:
    global _SERVICES
    if _SERVICES is None:
        _SERVICES = build_services()
    return _SERVICES


@asynccontextmanager
async def lifespan(_: FastAPI):
    services()
    yield


app = FastAPI(title="good-first-issue-agent", version="0.2.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/api/health")
async def health() -> dict:
    current = services()
    budget_left = await asyncio.to_thread(current.budget.remaining)
    return {"status": "ok", "budget_left": budget_left}


@app.post("/api/recommend", response_model=RecommendResponse)
async def recommend_endpoint(payload: RecommendRequest, request: Request) -> RecommendResponse:
    current = services()
    client_ip = request.client.host if request.client else "unknown"
    if not current.limiter.allow(client_ip):
        raise HTTPException(
            status_code=429,
            detail="demasiadas peticiones",
            headers={"Retry-After": str(current.limiter.retry_after(client_ip))},
        )
    try:
        return await recommend(payload, current)
    except GitHubError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"Retry-After": "60"},
        ) from exc
