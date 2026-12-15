"""FastAPI app: lifespan, CORS and router mounting.

The frontend lives in `frontend/` (Astro on GitHub Pages); this app only serves
JSON. Start it with `uvicorn app.main:app`.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import build_services, configure_services, services
from app.api.routes import router
from app.core.config import get_settings

__all__ = ["app", "build_services", "configure_services", "services"]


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

app.include_router(router)
