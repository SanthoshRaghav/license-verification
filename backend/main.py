"""FastAPI application for the License Verification POC.

Phase 2 scope:

* expose ``GET /api/health`` for server liveness and configuration;
* serve the existing, approved frontend from ``frontend/`` at ``/``.

There is no provider integration, verification logic or frontend API
wiring in this phase. ``provider_ready`` is therefore always ``false``:
it reports that no browser provider is implemented, not that verification
is operational.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .config import load_config

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = REPOSITORY_ROOT / "frontend"

if not FRONTEND_DIR.is_dir():
    raise RuntimeError(
        f"Frontend directory not found: {FRONTEND_DIR}. "
        "Expected the approved frontend files in the sibling 'frontend' directory."
    )

# Fail fast with a clear ConfigurationError if BROWSER_PROVIDER is invalid.
settings = load_config()

app = FastAPI(
    title="License Verification",
    description="Phase 2 backend foundation: health endpoint and static frontend.",
    version="0.1.0",
    # Keep the Phase 2 surface to the documented routes only.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.get("/api/health")
def health() -> dict[str, str | bool]:
    """Return server liveness and selected provider name.

    This is not browser readiness and performs no provider calls.
    """
    return {
        "status": "ok",
        "browser_provider": settings.browser_provider,
        "provider_ready": False,
    }


# Mounted after the API route, so "/" cannot shadow /api/health.
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
