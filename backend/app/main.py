from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse

from .cleanup.routes import router as cleanup_router
from .config import get_settings
from .demo.routes import router as demo_router
from .entities.routes import router as entities_router
from .etl.routes import router as etl_router
from .lookups.routes import router as lookups_router
from .mapping.routes import router as mapping_router
from .projects.routes import router as projects_router
from .report.routes import router as report_router
from .source.routes import router as source_router
from .studio import master_conn

core_router = APIRouter(prefix="/api", tags=["core"])


@core_router.get("/health")
def health():
    conn = master_conn()
    try:
        conn.execute("SELECT 1").fetchone()
    finally:
        conn.close()
    return {"status": "ok", "database": "ok"}


@core_router.get("/settings")
def ui_settings():
    # Plan 1: AI assistance is never enabled (Plan 2 wires ANTHROPIC_API_KEY in). The key itself
    # is never returned.
    return {"ai_enabled": False, "model": None}


def _mount_spa(app: FastAPI, web_dir: Path) -> None:
    """Serve the built SPA from web_dir: real files as-is, any other non-/api GET -> index.html."""
    root = web_dir.resolve()
    index = root / "index.html"
    if not index.is_file():
        return  # tests / backend-only dev: nothing to serve

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(404, "Not Found")
        if full_path:
            candidate = (root / full_path).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def create_app(web_dir: Path | None = None) -> FastAPI:
    app = FastAPI(title="Migration Studio")
    for r in (core_router, projects_router, source_router, entities_router, etl_router,
              lookups_router, mapping_router, demo_router, report_router, cleanup_router):
        app.include_router(r)
    _mount_spa(app, web_dir if web_dir is not None else get_settings().web_dir)
    return app


app = create_app()
