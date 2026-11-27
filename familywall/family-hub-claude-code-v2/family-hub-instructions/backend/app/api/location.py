import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.db import get_db
from app.models import User
from app.schemas.location import LocationOverviewOut, LocationReportIn, LocationReportOut, SharingIn, SharingOut
from app.services import location as svc

router = APIRouter(prefix="/families/{family_id}", tags=["location"])


@router.get("/locations", response_model=LocationOverviewOut)
def list_locations(family_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Members of this family; positions only for members who currently share with it."""
    return svc.overview(db, family_id, user)


@router.put("/location/sharing", response_model=SharingOut)
def set_sharing(family_id: uuid.UUID, data: SharingIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Turn the caller's own sharing on or off. Off deletes the stored position immediately."""
    return svc.set_sharing(db, family_id, user, data.enabled)


@router.put("/location/me", response_model=LocationReportOut)
def report_location(
    family_id: uuid.UUID, data: LocationReportIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    return svc.report(db, family_id, user, data)
