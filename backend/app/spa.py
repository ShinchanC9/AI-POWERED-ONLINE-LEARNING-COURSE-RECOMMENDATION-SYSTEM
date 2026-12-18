"""Serve the built single-page app: static assets, with index.html for client-side routes."""
from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

# Scripts/styles/images come from our own origin only; the API stays on the same origin.
_CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'")


class SPAStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        path = path.replace("\\", "/")                      # StaticFiles hands us OS-style separators
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)                       # unknown API route: JSON 404, never the SPA
        try:
            resp = await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or "." in path.rsplit("/", 1)[-1]:
                raise                                       # missing asset stays a 404
            resp = await super().get_response("index.html", scope)
        resp.headers["content-security-policy"] = _CSP
        if path.startswith("assets/"):
            resp.headers["cache-control"] = "public, max-age=31536000, immutable"
        elif "cache-control" not in resp.headers:
            resp.headers["cache-control"] = "no-cache"
        return resp
