"""Heliotrope backend — scheduling, carbon, forecasting, coordination, execution.

POST /api/v1/schedule runs the real engines (ASAP/Greedy/CP-SAT); classification
and feasibility are pure physical reasoning and are live.
"""

from importlib.metadata import version
from pathlib import Path
import tomllib

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api.routes import account, carbon, coordination, execution, forecast, health, loads, pool, schedule
from .core import config

_project_file = Path(__file__).resolve().parents[1] / "pyproject.toml"
try:
    with _project_file.open("rb") as project_file:
        _version = tomllib.load(project_file)["project"]["version"]
except FileNotFoundError:
    _version = version("heliotrope-backend")

app = FastAPI(title="Heliotrope Backend", version=_version)

# The frontend runs on a different origin (Next.js on :3000, this API on :8000).
# Without CORS every browser fetch() fails while curl keeps working, which makes
# the UI report "backend unreachable" for a backend that is perfectly healthy.
#
# Credentials + wildcard is an invalid combination: browsers reject
# `Access-Control-Allow-Origin: *` on credentialed requests, and Starlette
# documents that `allow_origins=["*"]` must not be paired with
# `allow_credentials=True`. Explicit origins echo a single origin and work
# with credentials; a configured "*" therefore gets a credential-less
# middleware so production explicit origins keep working.
_explicit_origins = [o for o in config.CORS_ALLOW_ORIGINS if o != "*"]
_wildcard_requested = "*" in config.CORS_ALLOW_ORIGINS
# One middleware only: Starlette answers preflights in the outermost CORS layer, so
# stacking several makes the first one reject origins that a later one would allow.
if _wildcard_requested:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
elif _explicit_origins or config.CORS_ALLOW_LOCALHOST_IN_DEVELOPMENT:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_explicit_origins,
        allow_origin_regex=(
            r"http://(localhost|127\.0\.0\.1)(:\d+)?"
            if config.CORS_ALLOW_LOCALHOST_IN_DEVELOPMENT
            else None
        ),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    """Give schema rejections the same error vocabulary as the routes do.

    Phase 5 added several endpoints whose invalid input is rejected by a model
    validator rather than by a route (a partial-slot deadline buffer, a
    coverage outside (0, 1)). Without this handler FastAPI answers those with a
    bare pydantic error list and no `code`, so a client would have to special-case
    which endpoints use which shape. `detail` is preserved exactly as FastAPI
    produced it, so nothing existing changes.
    """
    return JSONResponse(
        status_code=422,
        content={
            # jsonable_encoder is required, not cosmetic: a pydantic error's
            # `ctx` can hold the raw ValueError that caused it, which is not
            # JSON serializable and turns this 422 into a 500.
            "detail": jsonable_encoder(exc.errors()),
            "code": "invalid_request",
            "message": "the request body did not validate",
        },
    )


@app.exception_handler(ResponseValidationError)
async def _response_validation_error(request: Request, exc: ResponseValidationError):
    """A response that fails its own schema is a server bug, not a client one."""
    return JSONResponse(
        status_code=500,
        content={
            "detail": jsonable_encoder(exc.errors()),
            "code": "internal_error",
            "message": "the server produced an invalid response",
        },
    )


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    """Give framework HTTP errors (404, 405, ...) the same {detail, code, message} shape."""
    code = "not_found" if exc.status_code == 404 else "http_error"
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": str(exc.detail), "code": code, "message": str(exc.detail)},
    )


@app.exception_handler(Exception)
async def _unhandled_error(request: Request, exc: Exception):
    """Last-resort guard: never leak a bare 500 without code/message."""
    return JSONResponse(
        status_code=500,
        content={"detail": "internal server error", "code": "internal_error", "message": "internal server error"},
    )


app.include_router(health.router, prefix="/api/v1", tags=["health"])
app.include_router(schedule.router, prefix="/api/v1", tags=["schedule"])
app.include_router(carbon.router, prefix="/api/v1", tags=["carbon"])
app.include_router(forecast.router, prefix="/api/v1", tags=["forecast"])
app.include_router(loads.router, prefix="/api/v1", tags=["loads"])
app.include_router(coordination.router, prefix="/api/v1", tags=["coordination"])
app.include_router(account.router, prefix="/api/v1", tags=["account"])
app.include_router(execution.router, prefix="/api/v1", tags=["execution"])
app.include_router(pool.router, prefix="/api/v1", tags=["pool"])


@app.get("/")
def root() -> dict:
    return {"service": "heliotrope-backend", "docs": "/docs"}
