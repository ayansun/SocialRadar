"""Scheduler-only endpoint; never accepts user JWTs as job credentials."""
import hmac
import os
from fastapi import APIRouter, Depends, Header, HTTPException
from app.dependencies import get_current_user
from app.services import monitor_service

router = APIRouter(tags=['Monitoring'])


def require_scheduler(authorization: str | None = Header(default=None)):
    token = os.getenv('MONITOR_JOB_TOKEN', '')
    if len(token.encode()) < 32:
        raise HTTPException(503, 'External monitoring scheduler is not configured')
    expected = 'Bearer ' + token
    if not authorization or not hmac.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, 'Invalid scheduler credential')


@router.post('/api/internal/monitor/tick', dependencies=[Depends(require_scheduler)])
def tick():
    return monitor_service.run_due()


@router.get('/api/monitoring/status', dependencies=[Depends(get_current_user)])
def monitoring_status():
    return {'scheduler_configured': len(os.getenv('MONITOR_JOB_TOKEN', '').encode()) >= 32,
            'interval_seconds': monitor_service.INTERVAL_SECONDS,
            'notification_channel': 'in_app', 'classifier': 'explicit_request_v2'}
