"""Endpoints HTTP: solo JSON. La interfaz vive en `frontend/` (Astro)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import services
from app.core.budget import IpDailyExceeded, hash_ip
from app.services.agent import RecommendRequest, RecommendResponse, recommend
from app.services.github_client import GitHubError

router = APIRouter(prefix="/api")

DAILY_LIMIT_DETAIL = "límite diario de búsquedas alcanzado"


def _client_ip(request: Request) -> str:
    """IP del visitante para el cupo diario.

    Se usa la última entrada de `X-Forwarded-For`: es la que añade el proxy de
    Render. Las de la izquierda las puede inventar el cliente, así que no valen
    para limitar. Sin la cabecera se usa la IP de la conexión.
    """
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
    return {"status": "ok", "budget_left": budget_left, "ip_budget_left": ip_budget_left}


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

    # Reserva una búsqueda del día antes de gastar llamadas a GitHub.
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
