"""FastAPI application for the License Verification POC.

Preserves the existing health, optional Browserless diagnostic and static
frontend serving, and adds the orchestration REST/SSE routes under
``/api/orchestration``.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

from fastapi import FastAPI
from fastapi.exception_handlers import (
    http_exception_handler as default_http_exception_handler,
)
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from .config import Settings, load_config
from .orchestration.api import router as orchestration_router
from .orchestration.runs import RunManager
from .providers.contract import (
    BrowserProvider,
    CleanupOutcome,
    ProbeOutcome,
    ProbeResult,
)
from .providers.selector import UnknownProviderError, create_provider

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = REPOSITORY_ROOT / "frontend"

if not FRONTEND_DIR.is_dir():
    raise RuntimeError(
        f"Frontend directory not found: {FRONTEND_DIR}. "
        "Expected the approved frontend files in the sibling 'frontend' directory."
    )

# Fail fast with a clear ConfigurationError if common configuration is invalid.
settings = load_config()


def _status_for(result: ProbeResult) -> int:
    if result.outcome == ProbeOutcome.SUCCESS and result.cleanup in (
        CleanupOutcome.COMPLETED,
        CleanupOutcome.NOT_REQUIRED,
    ):
        return 200
    if result.outcome == ProbeOutcome.CONFIGURATION_ERROR:
        return 503
    if result.outcome == ProbeOutcome.TIMEOUT:
        return 504
    return 502


def _serialize(result: ProbeResult) -> dict[str, object]:
    return {
        "provider": result.provider,
        "outcome": result.outcome.value,
        "page_title": result.page_title,
        "http_status": result.http_status,
        "error_code": result.error_code,
        "error_message": result.error_message,
        "cleanup": result.cleanup.value,
    }


def create_app(
    app_settings: Settings | None = None,
    provider_factory: Callable[[], BrowserProvider] | None = None,
) -> FastAPI:
    """Build the app and evaluate the Connection Test flag at startup."""
    config = app_settings if app_settings is not None else settings
    if provider_factory is None:
        provider_factory = lambda: create_provider(config.browser_provider)

    run_manager = RunManager()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            await run_manager.shutdown()

    app = FastAPI(
        title="License Verification",
        description=(
            "License verification backend with health, static frontend, "
            "orchestration REST/SSE and a default-disabled developer "
            "Connection Test API."
        ),
        version="0.4.0",
        lifespan=lifespan,
    )
    app.state.run_manager = run_manager

    # The root StaticFiles mount returns 405 for an unmatched POST path. The
    # removed old route and the disabled Connection Test route must be 404.
    missing_route_paths = {"/api/providers/probe"}
    if not config.enable_provider_connection_test:
        missing_route_paths.add("/api/providers/test-connection")

    @app.exception_handler(StarletteHTTPException)
    async def _missing_route_handler(
        request: Request,
        exc: StarletteHTTPException,
    ):
        if exc.status_code == 405 and request.url.path in missing_route_paths:
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        return await default_http_exception_handler(request, exc)

    @app.get("/api/health")
    def health() -> dict[str, str | bool]:
        """Return server liveness and local provider readiness.

        ``provider_ready`` is true only when the selected adapter is available
        and its required local configuration is present and valid. It never
        makes a remote call and is not proof of credential acceptance or
        connectivity.
        """
        try:
            ready = provider_factory().is_ready()
        except UnknownProviderError:
            ready = False

        return {
            "status": "ok",
            "browser_provider": config.browser_provider,
            "provider_ready": ready,
        }

    if config.enable_provider_connection_test:

        @app.post(
            "/api/providers/test-connection",
            summary="Connection Test API",
            description=(
                "Developer-only diagnostic, disabled by default via "
                "ENABLE_PROVIDER_CONNECTION_TEST. On explicit invocation it "
                "uses the configured provider and method to visit the fixed "
                "https://example.com/ target. This endpoint is not "
                "authentication and can consume Browserless credits."
            ),
        )
        async def connection_test() -> JSONResponse:
            """Run the fixed benign Connection Test on explicit invocation."""
            try:
                provider = provider_factory()
            except UnknownProviderError:
                unavailable = ProbeResult(
                    provider=config.browser_provider,
                    outcome=ProbeOutcome.CONFIGURATION_ERROR,
                    cleanup=CleanupOutcome.NOT_REQUIRED,
                    error_code="provider_unavailable",
                    error_message="The configured provider is not available.",
                )
                return JSONResponse(
                    status_code=503,
                    content=_serialize(unavailable),
                )

            try:
                result = await provider.probe()
            except Exception:
                # Never expose raw exceptions, headers, URLs or credentials.
                result = ProbeResult(
                    provider=config.browser_provider,
                    outcome=ProbeOutcome.PROVIDER_ERROR,
                    cleanup=CleanupOutcome.UNKNOWN,
                    error_code="provider_error",
                    error_message="The provider connection test failed unexpectedly.",
                )

            return JSONResponse(
                status_code=_status_for(result),
                content=_serialize(result),
            )

    app.include_router(orchestration_router)

    # Mounted after the API routes, so "/" cannot shadow /api/*.
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
    return app


app = create_app()
