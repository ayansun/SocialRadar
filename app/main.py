"""SocialRadar application entry point.

Run with:  uvicorn app.main:app --reload
"""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError, OperationalError

from app.api import assistant, auth, bluesky, demo, matches, monitoring, notifications, posts, stats, trackers
from app.errors import AppError

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(
    title="SocialRadar API",
    version="0.7.0",
    description=(
        "Find potential clients in social media posts.\n\n"
        "Create **trackers** with keywords, add **posts**, and the API creates "
        "**matches** (leads) and **notifications** automatically.\n\n"
        "All data is stored in PostgreSQL and survives server restarts. "
        "Search real public Bluesky posts through the official AppView API. "
        "Search previews are read-only. Tracker scans import relevant real posts; other posts are added manually "
        "or from a clearly labelled demo set. Threads has no live integration.\n\n"
        "**Authentication:** register with `POST /auth/register`, log in with "
        "`POST /auth/login` and use the token (Authorize button). Trackers, "
        "leads and notifications are private to their owner; admins see all."
    ),
    openapi_tags=[
        {"name": "Auth", "description": "Register, log in (JWT), current user"},
        {"name": "Trackers", "description": "Keyword trackers (Workflow 1)"},
        {"name": "Posts", "description": "Post ingestion and matching (Workflow 2)"},
        {"name": "Bluesky", "description": "Live public post search (JWT required)"},
        {"name": "Matches / Leads", "description": "Found leads and their status (Workflow 3)"},
        {"name": "Notifications", "description": "Created automatically for each new match"},
        {"name": "Other", "description": "Stats, health check, demo data"},
    ],
)


@app.middleware("http")
async def response_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # Account details, bearer tokens and private data must not enter a shared cache.
    if request.url.path.startswith(("/api/", "/auth/")):
        response.headers["Cache-Control"] = "no-store"
    elif request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(AppError)
def handle_app_error(request: Request, error: AppError) -> JSONResponse:
    """Turn business errors from services into JSON like {"detail": "..."}."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


@app.exception_handler(IntegrityError)
def handle_integrity_error(request: Request, error: IntegrityError) -> JSONResponse:
    """A database constraint was violated (duplicate, broken reference...)."""
    return JSONResponse(
        status_code=409,
        content={"detail": "The request conflicts with existing data"},
    )


@app.exception_handler(OperationalError)
def handle_database_unavailable(request: Request, error: OperationalError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "Database is unavailable"})


app.include_router(monitoring.router)
app.include_router(assistant.router)
app.include_router(auth.router)
app.include_router(bluesky.router)
app.include_router(trackers.router)
app.include_router(posts.router)
app.include_router(matches.router)
app.include_router(notifications.router)
app.include_router(stats.router)
app.include_router(demo.router)

# Frontend: static files plus index.html on the root URL.
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
