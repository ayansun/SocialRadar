from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.dependencies import get_current_user
from app.models import User
from app.schemas.assistant import SuggestRequest, SuggestResponse
from app.services import assistant_service

router = APIRouter(prefix="/api/assistant", tags=["Assistant"])


@router.get("/status")
def status(user: User = Depends(get_current_user)):
    return {"enabled": assistant_service.enabled(), "model": assistant_service.MODEL,
            "daily_user_limit": assistant_service.USER_DAILY_LIMIT, "billing_mode": "free_project_required"}


@router.post("/suggest", response_model=SuggestResponse)
def suggest(data: SuggestRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return assistant_service.suggest(db, user, data)
