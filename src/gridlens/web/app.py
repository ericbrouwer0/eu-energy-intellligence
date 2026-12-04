import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import plotly
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from gridlens.analytics.queries import Analytics, Query, WindowQuery
from gridlens.config import Settings
from gridlens.mcp.server import create_mcp
from gridlens.storage.snapshots import manifest

STATIC = Path(__file__).parent / "static"


def create_app(settings=None):
    settings = settings or Settings()
    service = Analytics(settings)
    mcp = create_mcp(settings)
    mcp_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="GridLens", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)

    @app.middleware("http")
    async def security(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin not in settings.allowed_origins:
            return JSONResponse({"detail": "Origin not allowed"}, 403)
        path = request.url.path
        protected = path.startswith("/mcp") or (
            settings.data_mode == "live" and path.startswith("/api")
        )
        if protected:
            if not settings.token or not secrets.compare_digest(
                request.headers.get("authorization", ""), "Bearer " + settings.token
            ):
                return JSONResponse({"detail": "Bearer token required"}, 401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse({"detail": "Invalid query or query resource limit exceeded"}, 400)

    @app.exception_handler(FileNotFoundError)
    async def unavailable(request, error):
        return JSONResponse({"detail": "No published data. Run gridlens seed or backfill."}, 503)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        service.freshness()
        return {"status": "ready", "mode": manifest(settings)["mode"]}

    @app.get("/api/datasets")
    def datasets():
        return service.datasets()

    @app.get("/api/freshness")
    def freshness():
        return service.freshness()

    @app.post("/api/query")
    def query(q: Query):
        return service.query(q)

    @app.post("/api/windows")
    def windows(q: WindowQuery):
        return service.windows(q)

    @app.post("/api/correlation")
    def correlation(q: Query):
        if q.dataset != "prices" or q.category == "all":
            raise ValueError("Specify price market and generation category")
        return service.correlation(q.markets[0], q.start, q.end, q.category)

    @app.get("/vendor/plotly.js")
    def plotly_js():
        return FileResponse(
            Path(plotly.__file__).parent / "package_data/plotly.min.js",
            media_type="text/javascript",
        )

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.mount("/mcp", mcp_app)
    return app
