from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.db import SessionLocal
from app.core.i18n import LanguageMiddleware


@asynccontextmanager
async def lifespan(_: FastAPI):
    scheduler = None
    if settings.SCHEDULER_ENABLED:
        from app.services.reports.scheduling import SchedulerThread
        scheduler = SchedulerThread()
        scheduler.start()
    yield
    if scheduler:
        scheduler.stop()


app = FastAPI(
    title=settings.APP_NAME, version="0.1.0", lifespan=lifespan,
    docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(LanguageMiddleware)

app.include_router(api_router)


@app.exception_handler(403)
async def _forbidden_handler(_: Request, exc):
    return JSONResponse(status_code=403, content={"detail": getattr(exc, "detail", "Interdit")})


@app.get("/health", tags=["health"])
def health() -> dict:
    checks = {"db": False, "migrations": False}
    try:
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
            checks["db"] = True
            rev = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
            checks["migrations"] = rev is not None
            checks["migration_rev"] = rev
        finally:
            db.close()
    except Exception as e:
        checks["error"] = str(e)

    healthy = checks["db"] and checks["migrations"]
    return {"status": "ok" if healthy else "degraded", "env": settings.ENV, "checks": checks}
