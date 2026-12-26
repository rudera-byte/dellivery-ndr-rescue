"""FastAPI application entrypoint with CSP headers, startup seeding, and static SPA serving."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from app.api.chat_routes import router as chat_router
from app.api.eval_routes import router as eval_router
from app.api.ops_routes import router as ops_router
from app.api.webhook_routes import router as webhook_router
from app.config import get_settings
from app.db import BrandConfig, init_db, get_session_factory
from app.tenant_service import resolve_or_create_tenant

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("dellivery")

DEFAULT_BRANDS = [
    ("Wakefit", "warm_concise", '["reattempt","address_update","prepaid","rto"]', '["en","hi","hinglish","ta"]'),
    ("boAt", "friendly_crisp", '["reattempt","address_update","prepaid","rto"]', '["en","hi","hinglish","ta"]'),
    ("Mamaearth", "warm_concise", '["reattempt","address_update","prepaid","rto"]', '["en","hi","hinglish","ta"]'),
    ("Bewakoof", "casual_friendly", '["reattempt","address_update","prepaid","rto"]', '["en","hi","hinglish","ta"]'),
    ("Plum", "warm_concise", '["reattempt","address_update","prepaid","rto"]', '["en","hi","hinglish","ta"]'),
    ("Snitch", "crisp_modern", '["reattempt","address_update","prepaid","rto"]', '["en","hi","hinglish","ta"]'),
    ("Sugar Cosmetics", "warm_concise", '["reattempt","address_update","prepaid","rto"]', '["en","hi","hinglish","ta"]'),
    ("The Souled Store", "casual_friendly", '["reattempt","address_update","prepaid","rto"]', '["en","hi","hinglish","ta"]'),
    ("Bombay Shaving Co", "direct_polite", '["reattempt","address_update","prepaid","rto"]', '["en","hi","hinglish","ta"]'),
    ("Lenskart Lite", "formal_helpful", '["reattempt","address_update","rto"]', '["en","hi","hinglish","ta"]'),
]


async def _seed_defaults() -> None:
    sf = get_session_factory()
    async with sf() as session:
        async with session.begin():
            for brand, tone, actions, langs in DEFAULT_BRANDS:
                exists = (await session.execute(select(BrandConfig).where(BrandConfig.brand == brand))).scalar_one_or_none()
                if not exists:
                    session.add(BrandConfig(brand=brand, tone=tone, allowed_actions_json=actions, languages_json=langs))
    s = get_settings()
    if s.tms_api_key:
        await resolve_or_create_tenant(s.tms_api_key, is_owned=True, label="demo-sandbox")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    await _seed_defaults()
    logger.info("Dellivery NDR Rescue started (eval_hooks=%s)", get_settings().enable_eval_hooks)
    yield


app = FastAPI(title="Dellivery NDR Rescue", version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none';"
    )
    return response


@app.get("/health")
async def health():
    s = get_settings()
    return {
        "status": "ok",
        "eval_hooks_enabled": s.enable_eval_hooks,
        "tms_configured": bool(s.tms_api_key),
        "llm_provider": "gemini" if s.gemini_api_key else ("openrouter" if s.openrouter_api_key else "heuristic"),
    }


app.include_router(eval_router)
app.include_router(ops_router)
app.include_router(chat_router)
app.include_router(webhook_router)

# Serve built React SPA if present
_FRONTEND_DIST = next(
    (
        p
        for p in (
            Path(__file__).resolve().parents[2] / "frontend" / "dist",
            Path(__file__).resolve().parents[3] / "frontend" / "dist",
        )
        if p.exists()
    ),
    Path(__file__).resolve().parents[2] / "frontend" / "dist",
)
if _FRONTEND_DIST.exists():
    if (_FRONTEND_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=_FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        candidate = _FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_FRONTEND_DIST / "index.html")
