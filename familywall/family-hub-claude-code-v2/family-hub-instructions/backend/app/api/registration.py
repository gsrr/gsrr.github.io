"""Registration security endpoints (Enhancement Phase 3). All POSTs pass the CSRF dependency."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.schemas.registration import (
    ChallengeIn, ChallengeOut, ChallengeVerifyIn, ChallengeVerifyOut, EmailSendIn, EmailSendOut,
    EmailVerifyIn, GrantOut, RegistrationConfigOut, RegistrationStartIn, RegistrationStartOut,
)
from app.services import registration as svc
from app.services.canvas_games import Tap

router = APIRouter(prefix="/auth", tags=["registration"])


@router.get("/registration/config", response_model=RegistrationConfigOut)
def registration_config():
    """Which security modules are enabled (the backend YAML is authoritative)."""
    return svc.public_config()


@router.post("/registration/start", response_model=RegistrationStartOut, status_code=201)
def start(data: RegistrationStartIn, db: Session = Depends(get_db)):
    return svc.start(db, data.username, data.password, data.display_name, data.email)


@router.post("/challenges", response_model=ChallengeOut, status_code=201)
def new_challenge(data: ChallengeIn, db: Session = Depends(get_db)):
    return svc.issue_challenge(db, data.flow_token, data.accessible)


@router.post("/challenges/{challenge_id}/verify", response_model=ChallengeVerifyOut)
def verify_challenge(challenge_id: uuid.UUID, data: ChallengeVerifyIn, db: Session = Depends(get_db)):
    taps = [Tap(t=e.t, x=e.x, y=e.y) for e in data.events]
    return svc.verify_challenge(db, challenge_id, data.flow_token, taps)


@router.post("/email/send", response_model=EmailSendOut)
def send_email_code(data: EmailSendIn, db: Session = Depends(get_db)):
    """Send (or re-send) the verification code. Earlier codes of the flow stop working."""
    return svc.send_code(db, data.flow_token, data.game_grant)


@router.post("/email/resend", response_model=EmailSendOut)
def resend_email_code(data: EmailSendIn, db: Session = Depends(get_db)):
    return svc.send_code(db, data.flow_token, data.game_grant)


@router.post("/email/verify", response_model=GrantOut)
def verify_email_code(data: EmailVerifyIn, db: Session = Depends(get_db)):
    return svc.verify_code(db, data.flow_token, data.code)
