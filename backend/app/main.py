"""FastAPI application factory.

Run locally:  uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.app.config import ConfigError, Settings, get_settings
from backend.app.db import make_engine
from backend.app.deps import csrf_protect
from backend.app.middleware import SecurityMiddleware
from backend.app.routers import admin, analytics, auth, courses, health, me, recommendations
from backend.app.routers import llm as llm_routes
from backend.app.security import RateLimiter
from backend.app.spa import SPAStaticFiles
from backend.app.services.recommender import Recommender
from llm.ollama import OllamaProvider
from llm.provider import DisabledProvider
from llm.service import LLMService

log = logging.getLogger("course_api")


def build_llm(settings: Settings) -> LLMService:
    if not settings.llm_enabled:
        return LLMService(DisabledProvider())
    return LLMService(OllamaProvider(settings.ollama_base_url, settings.ollama_model,
                                     timeout_s=settings.llm_timeout_s, num_ctx=settings.llm_num_ctx,
                                     keep_alive=settings.llm_keep_alive, allow_remote=settings.llm_allow_remote))


def create_app(settings: Settings | None = None, recommender: Recommender | None = None,
               llm_service: LLMService | None = None) -> FastAPI:
    settings = settings or get_settings()
    problems = settings.production_problems()
    if problems:
        raise ConfigError("Unsafe production configuration: " + "; ".join(problems))
    if settings.serve_frontend and not (settings.frontend_dist / "index.html").is_file():
        raise ConfigError("SERVE_FRONTEND is on but FRONTEND_DIST has no built index.html (run the frontend build)")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        rec = recommender
        if rec is None:
            rec = (Recommender.from_artifacts(settings.artifacts_dir, settings.embedding_device)
                   if settings.load_recommender else Recommender(error="disabled"))
        rec.refresh_signals(app.state.engine)
        app.state.recommender = rec
        if settings.llm_warmup and hasattr(app.state.llm.provider, "warm_up"):
            threading.Thread(target=app.state.llm.provider.warm_up, daemon=True).start()
        yield
        app.state.engine.dispose()
        if hasattr(app.state.llm.provider, "close"):
            app.state.llm.provider.close()

    docs = not settings.is_production
    app = FastAPI(title="Course Recommendation API", version="1.0.0", lifespan=lifespan,
                  dependencies=[Depends(csrf_protect)],
                  docs_url="/api/docs" if docs else None, redoc_url=None,
                  openapi_url="/api/openapi.json" if docs else None)
    app.state.settings = settings
    app.state.engine = make_engine(settings.database_url.get_secret_value())
    app.state.limiter = RateLimiter()
    app.state.analytics_cache = None
    app.state.llm = llm_service or build_llm(settings)

    if "*" not in settings.allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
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

    for r in (health, auth, courses, recommendations, llm_routes, me, analytics, admin):
        app.include_router(r.router)
    if settings.serve_frontend:      # last, so it can never shadow an API route
        app.mount("/", SPAStaticFiles(directory=settings.frontend_dist), name="spa")
    return app
