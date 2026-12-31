"""Application factory and the browser security boundary."""

from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import VERSION, router
from app.core.config import PROJECT_ROOT, Settings
from app.core.runtime import build_runtime

COOKIE = "prism_session"  # internal compatibility name
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
}


def create_app(
    settings: Settings | None = None, data_dir: Path | None = None,
    transport: Callable | None = None, tracer: object | None = None,
) -> FastAPI:
    """Run with: uvicorn app.main:create_app --factory"""
    app = FastAPI(title="DataVeda", version=VERSION, docs_url=None, redoc_url=None)
    app.state.runtime = build_runtime(settings, data_dir, transport, tracer)

    @app.middleware("http")
    async def workspace_boundary(request: Request, call_next):
        origin = request.headers.get("origin")
        writing = request.method not in ("GET", "HEAD", "OPTIONS")
        if writing and origin and urlsplit(origin).netloc != request.headers.get("host"):
            response = JSONResponse({"detail": "Cross-origin request refused"}, 403)
        else:
            session = app.state.runtime.sessions.get(request.cookies.get(COOKIE))
            request.state.session = session
            response = await call_next(request)
            response.set_cookie(
                COOKIE, session.id, max_age=8 * 3600, httponly=True,
                samesite="strict", secure=request.url.scheme == "https")
        response.headers.update(SECURITY_HEADERS)
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(router)
    frontend = PROJECT_ROOT / "frontend" / "dist"
    if frontend.exists():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app
