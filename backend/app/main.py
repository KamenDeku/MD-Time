"""Aplicación FastAPI: API de la fase 2 y frontend compilado (frontend/dist), si existe."""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .api import (
    AppContext,
    build_router,
    lifespan,
    register_error_handlers,
    register_security_middleware,
)
from .config import PORT
from .desktop import build_router as build_desktop_router
from .health import health_payload

HOST = "127.0.0.1"
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIST_DIR = PROJECT_ROOT / "frontend" / "dist"  # solo con el código fuente; empaquetada, MUSICA_WEB

# En Windows los tipos salen del registro y alguno puede estar mal: el navegador no ejecutaría la página.
for _type, _extension in (
    ("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg"),
    ("application/manifest+json", ".webmanifest"),
):
    mimetypes.add_type(_type, _extension)


def default_dist_dir() -> Path:
    """Carpeta del frontend compilado: ``MUSICA_WEB`` o la del repositorio."""
    configured = os.environ.get("MUSICA_WEB", "").strip()
    return Path(configured).expanduser() if configured else DEFAULT_DIST_DIR


def default_data_dir() -> Path:
    """Raíz de datos: MUSICA_DIR o ``~/Musica-app`` (§2, D1)."""
    configured = os.environ.get("MUSICA_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / "Musica-app"


def create_app(
    dist_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
    analyzer=None,
    downloader=None,
    avatar_fetcher=None,
    local_dir: Optional[Path] = None,
    launcher=None,
    searcher=None,
    thumbnail_fetcher=None,
    cookies=None,
    mix_reader=None,
    ai_provider_factory=None,
) -> FastAPI:
    app = FastAPI(
        title="MD-Time",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    ctx = AppContext(
        data_dir or default_data_dir(),
        analyzer=analyzer,
        downloader=downloader,
        avatar_fetcher=avatar_fetcher,
        local_dir=local_dir,
        launcher=launcher,
        searcher=searcher,
        thumbnail_fetcher=thumbnail_fetcher,
        cookies=cookies,
        mix_reader=mix_reader,
        ai_provider_factory=ai_provider_factory,
    )
    app.state.ctx = ctx

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    # El control de seguridad queda por fuera para que incluso los errores de Host
    # reciban las cabeceras comunes.
    register_security_middleware(app)
    register_error_handlers(app)

    @app.get("/api/health")
    def health() -> dict:
        return health_payload()

    app.include_router(build_router(ctx))
    app.include_router(build_desktop_router(ctx))

    dist = default_dist_dir() if dist_dir is None else dist_dir
    if dist.is_dir() and (dist / "index.html").is_file():
        # Se monta al final para que /api/* tenga prioridad.
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")

    return app


app = create_app()
