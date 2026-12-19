"""HTTP endpoints: JSON only. The interface lives in `frontend/` (Astro)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import services
from app.core.budget import IpDailyExceeded, hash_ip, seconds_until_utc_midnight
from app.core.config import get_settings
from app.services.agent import RecommendRequest, RecommendResponse, recommend
from app.services.github_client import GitHubError

router = APIRouter(prefix="/api")

DAILY_LIMIT_DETAIL = "límite diario de búsquedas alcanzado"


def _client_ip(request: Request) -> str:
    """Visitor IP for the daily quota.

    Prefers Vercel's trusted edge headers (`x-real-ip`, `x-vercel-forwarded-for`).
    Otherwise uses the last entry of `X-Forwarded-For` (added by the proxy);
    entries on the left can be spoofed by the client. Without headers we fall
    back to the connection IP.
    """
    for header in ("x-real-ip", "x-vercel-forwarded-for"):
        value = request.headers.get(header, "").strip()
        if value:
            return value.split(",")[-1].strip()
    forwarded = request.headers.get("x-forwarded-for", "")
    hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    if hops:
        return hops[-1]
    return request.client.host if request.client else "unknown"


def _ip_left(current, ip: str) -> int | None:
    if current.ip_daily is None:
        return None
    return current.ip_daily.remaining(hash_ip(ip))


@router.get("/health")
async def health(request: Request) -> dict:
    current = services()
    budget_left = await asyncio.to_thread(current.budget.remaining)
    ip_budget_left = await asyncio.to_thread(_ip_left, current, _client_ip(request))
    cfg = get_settings()
    reset_at = (
        datetime.now(UTC) + timedelta(seconds=seconds_until_utc_midnight())
    ).isoformat(timespec="seconds")
    return {
        "status": "ok",
        "budget_left": budget_left,
        "budget_limit": current.budget.limit,
        "budget_reset_at": reset_at,
        "ai_enabled": getattr(current.llm, "name", "null") != "null",
        "ip_budget_left": ip_budget_left,
        "ip_budget_limit": current.ip_daily.limit if current.ip_daily is not None else None,
        "gemini_key_set": bool(cfg.gemini_api_key),
        "ip_salt_set": bool(cfg.ip_hash_salt),
    }


@router.post("/recommend", response_model=RecommendResponse)
async def recommend_endpoint(payload: RecommendRequest, request: Request) -> RecommendResponse:
    current = services()
    ip = _client_ip(request)
    if not current.limiter.allow(ip):
        raise HTTPException(
            status_code=429,
            detail="demasiadas peticiones",
            headers={"Retry-After": str(current.limiter.retry_after(ip))},
        )

    # Reserve one search of the day before spending GitHub calls.
    ip_hash = hash_ip(ip)
    ip_budget_left: int | None = None
    if current.ip_daily is not None:
        try:
            ip_budget_left = await asyncio.to_thread(current.ip_daily.consume, ip_hash)
        except IpDailyExceeded as exc:
            raise HTTPException(
                status_code=429,
                detail=DAILY_LIMIT_DETAIL,
                headers={"Retry-After": str(exc.retry_after)},
            ) from exc

    try:
        result = await recommend(payload, current)
    except GitHubError as exc:
        if current.ip_daily is not None:
            await asyncio.to_thread(current.ip_daily.refund, ip_hash)
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"Retry-After": "60"},
        ) from exc

    return result.model_copy(update={"ip_budget_left": ip_budget_left})
