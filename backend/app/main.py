"""FastAPI application factory.

Run locally:  uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.config import Settings, get_settings
from backend.app.db import make_engine
from backend.app.deps import csrf_protect
from backend.app.middleware import SecurityMiddleware
from backend.app.routers import admin, analytics, auth, courses, health, me, recommendations
from backend.app.security import RateLimiter
from backend.app.services.recommender import Recommender

log = logging.getLogger("course_api")


def create_app(settings: Settings | None = None, recommender: Recommender | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        rec = recommender
        if rec is None:
            rec = (Recommender.from_artifacts(settings.artifacts_dir, settings.embedding_device)
                   if settings.load_recommender else Recommender(error="disabled"))
        rec.refresh_signals(app.state.engine)
        app.state.recommender = rec
        yield
        app.state.engine.dispose()

    docs = not settings.is_production
    app = FastAPI(title="Course Recommendation API", version="1.0.0", lifespan=lifespan,
                  dependencies=[Depends(csrf_protect)],
                  docs_url="/api/docs" if docs else None, redoc_url=None,
                  openapi_url="/api/openapi.json" if docs else None)
    app.state.settings = settings
    app.state.engine = make_engine(settings.database_url.get_secret_value())
    app.state.limiter = RateLimiter()
    app.state.analytics_cache = None

    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["content-type", "x-csrf-token", "x-request-id"], max_age=600)
    app.add_middleware(SecurityMiddleware, max_body_bytes=settings.max_body_bytes, hsts=settings.secure_cookies)

    # ------------------------------------------------------------ error handling
    def _rid(request: Request) -> str | None:
        return request.scope.get("state", {}).get("request_id")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        return JSONResponse({"detail": exc.detail, "request_id": _rid(request)}, status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Never echo submitted values back (they may be passwords); report location + message only.
        errors = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", "invalid"), "type": e.get("type")}
                  for e in exc.errors()]
        return JSONResponse({"detail": errors, "request_id": _rid(request)}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error request_id=%s path=%s", _rid(request), request.url.path)
        return JSONResponse({"detail": "Internal server error", "request_id": _rid(request)}, status_code=500)

    for r in (health, auth, courses, recommendations, me, analytics, admin):
        app.include_router(r.router)
    return app
