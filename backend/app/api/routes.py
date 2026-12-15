"""Endpoints HTTP: solo JSON. La interfaz vive en `frontend/` (Astro)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import services
from app.services.agent import RecommendRequest, RecommendResponse, recommend
from app.services.github_client import GitHubError

router = APIRouter(prefix="/api")


@router.get("/health")
async def health() -> dict:
    current = services()
    budget_left = await asyncio.to_thread(current.budget.remaining)
    return {"status": "ok", "budget_left": budget_left}


@router.post("/recommend", response_model=RecommendResponse)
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
