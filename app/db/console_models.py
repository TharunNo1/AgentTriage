"""Human access and application-specific console state (migration 0003)."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models import JsonDict


class Application(Base):
    __tablename__ = "console_applications"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    service: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    approval_seconds: Mapped[int | None] = mapped_column(Integer)
    silence_minutes: Mapped[int | None] = mapped_column(Integer)
    version: Mapped[int] = mapped_column(default=1)
    health: Mapped[dict[str, object] | None] = mapped_column(JsonDict)


class Person(Base):
    __tablename__ = "console_people"

    subject: Mapped[str] = mapped_column(String(255), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))


class Membership(Base):
    __tablename__ = "console_memberships"
    __table_args__ = (CheckConstraint("can_write OR NOT can_configure", name="configure_requires_write"),)

    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(Application.id), primary_key=True)
    subject: Mapped[str] = mapped_column(ForeignKey(Person.subject), primary_key=True)
    can_write: Mapped[bool] = mapped_column(Boolean)
    can_configure: Mapped[bool] = mapped_column(Boolean)


class Invitation(Base):
    __tablename__ = "console_invitations"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(Application.id))
    email: Mapped[str] = mapped_column(String(254))
    can_write: Mapped[bool] = mapped_column(Boolean)
    can_configure: Mapped[bool] = mapped_column(Boolean)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ConfigChange(Base):
    __tablename__ = "console_config_changes"

    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(Application.id), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(255))
    fields: Mapped[list[str]] = mapped_column(JsonDict)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
