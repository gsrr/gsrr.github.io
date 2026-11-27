"""Family Location (Enhancement Phase 5): opt-in sharing and ONLY the latest position.

Both tables reference family_members with ON DELETE CASCADE, so leaving or being removed from a
family (or deleting the family) deletes the member's sharing state and position for that family.
No history is kept: one row per (family, member).
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKeyConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, updated_at_col

_MEMBER_FK = dict(
    columns=["family_id", "user_id"],
    refcolumns=["family_members.family_id", "family_members.user_id"],
    ondelete="CASCADE",
)


class FamilyLocationShare(Base):
    __tablename__ = "family_location_shares"
    __table_args__ = (ForeignKeyConstraint(**_MEMBER_FK, name="fk_family_location_shares_member"),)

    family_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = updated_at_col()


class FamilyMemberLocation(Base):
    __tablename__ = "family_member_locations"
    __table_args__ = (
        ForeignKeyConstraint(**_MEMBER_FK, name="fk_family_member_locations_member"),
        CheckConstraint("latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180", name="coordinates"),
        CheckConstraint("accuracy >= 0", name="accuracy"),
    )

    family_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    accuracy: Mapped[float] = mapped_column(Float, nullable=False)  # metres
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)  # device fix time
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)  # server time
