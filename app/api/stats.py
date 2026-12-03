from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import User
from app.schemas.stats import StatsResponse
from app.services import stats_service

router = APIRouter(tags=["Other"])


@router.get("/api/stats", response_model=StatsResponse, summary="Dashboard numbers")
def get_stats(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return stats_service.get_stats(db, user)


@router.get("/health", summary="Health check")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready", summary="Database readiness check")
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
