import uuid
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from sqlalchemy import Date, cast, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.db.console_models import Application, ConfigChange, Invitation, Membership, Person
from app.db.models import AlertSignalRow, Incident, IncidentEvent
from app.db.repositories import decode_cursor, encode_cursor
from app.domain.models import TERMINAL_STATUSES, IncidentStatus


def bucket(status: IncidentStatus) -> str:
    if status in TERMINAL_STATUSES:
        return "Closed"
    return "Open" if status in (IncidentStatus.NEW, IncidentStatus.ESCALATED) else "In Progress"


def effective_approval_window(override: int | None, deployment_limit: int) -> int:
    return deployment_limit if override is None else min(override, deployment_limit)


def counts() -> dict[str, int]:
    return {"Open": 0, "In Progress": 0, "Closed": 0}


class ConsoleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def register(self, subject: str, name: str) -> None:
        await self.session.execute(insert(Person).values(subject=subject, name=name).on_conflict_do_nothing())

    async def invite(self, invite: Invitation, service: str, name: str) -> None:
        await self.session.execute(insert(Application).values(service=service, name=name).on_conflict_do_nothing())
        invite.app_id = (await self.session.execute(select(Application.id).where(Application.service == service))).scalar_one()
        self.session.add(invite)

    async def redeem(self, subject: str, email: str, digest: str) -> None:
        invite = await self.session.get(Invitation, digest, with_for_update=True)
        if invite is None or invite.expires_at <= datetime.now(UTC) or invite.email != email:
            raise ForbiddenError("Invitation is expired, already redeemed, or belongs to another account")

        await self.session.execute(
            insert(Membership)
            .values(subject=subject, app_id=invite.app_id, can_write=invite.can_write, can_configure=invite.can_configure)
            .on_conflict_do_nothing()
        )
        await self.session.delete(invite)

    async def access(
        self, app_id: uuid.UUID, subject: str, *, write: bool = False, configure: bool = False, lock: bool = False
    ) -> tuple[Application, Membership]:
        query = select(Application, Membership).join(Membership).where(Application.id == app_id, Membership.subject == subject)
        if lock:
            query = query.with_for_update()
        row = (await self.session.execute(query)).one_or_none()
        if row is None:
            raise NotFoundError("Application unavailable")
        app, member = row
        if (write and not member.can_write) or (configure and not member.can_configure):
            raise ForbiddenError("Your application role does not permit this action")
        return app, member

    async def dashboard(self, subject: str) -> list[dict[str, object]]:
        rows = await self.session.execute(
            select(Application, Membership, Incident.status, func.count(Incident.id))
            .join(Membership, Membership.app_id == Application.id)
            .outerjoin(Incident, func.lower(func.trim(Incident.service)) == Application.service)
            .where(Membership.subject == subject)
            .group_by(Application.id, Membership.app_id, Membership.subject, Incident.status)
            .order_by(Application.name, Application.id)
        )
        cards: dict[uuid.UUID, dict[str, object]] = {}
        totals: dict[uuid.UUID, dict[str, int]] = {}
        for app, member, status, count in rows:
            summary = totals.setdefault(app.id, counts())
            if status:
                summary[bucket(status)] += count
            cards[app.id] = dict(
                id=app.id,
                name=app.name,
                service=app.service,
                can_write=member.can_write,
                can_configure=member.can_configure,
                counts=summary,
            )
        return list(cards.values())

    async def incident(self, service: str, incident_id: uuid.UUID, *, lock: bool = False) -> Incident:
        query = select(Incident).where(Incident.id == incident_id, func.lower(func.trim(Incident.service)) == service)
        incident = await self.session.scalar(query.with_for_update() if lock else query)
        if incident is None:
            raise NotFoundError("Incident unavailable in this application")
        return incident

    async def page(
        self, service: str, *, q: str, status: IncidentStatus | None, assignee: str | None, review: bool, cursor: str | None
    ) -> tuple[list[Incident], str | None]:
        query = select(Incident).where(func.lower(func.trim(Incident.service)) == service)
        if q:
            match = Incident.title.icontains(q, autoescape=True)
            with suppress(ValueError):
                match = or_(match, Incident.id == uuid.UUID(q))
            query = query.where(match)
        if status:
            query = query.where(Incident.status == status)
        if assignee:
            assigned = Incident.assignee == assignee
            if review:
                assigned = or_(assigned, Incident.status == IncidentStatus.AWAITING_APPROVAL)
            query = query.where(assigned, Incident.status.not_in(TERMINAL_STATUSES))
        if cursor:
            when, ident = decode_cursor(cursor)
            query = query.where(or_(Incident.created_at < when, (Incident.created_at == when) & (Incident.id < ident)))
        rows = list(await self.session.scalars(query.order_by(Incident.created_at.desc(), Incident.id.desc()).limit(51)))
        return rows[:50], encode_cursor(rows[49].created_at, rows[49].id) if len(rows) > 50 else None

    async def stats(self, service: str, days: int) -> dict[str, dict[str, int]]:
        today = datetime.now(UTC).date()
        start = today - timedelta(days=days - 1)
        day = cast(func.timezone("UTC", Incident.created_at), Date)
        rows = await self.session.execute(
            select(day, Incident.status, func.count())
            .where(func.lower(func.trim(Incident.service)) == service, day.between(start, today))
            .group_by(day, Incident.status)
        )
        series = {(start + timedelta(days=i)).isoformat(): counts() for i in range(days)}
        for on_date, status, count in rows:
            series[on_date.isoformat()][bucket(status)] += count
        return series

    async def analysis(self, incident_id: uuid.UUID) -> dict[str, object]:
        data = await self.session.scalar(
            select(IncidentEvent.data)
            .where(IncidentEvent.incident_id == incident_id, IncidentEvent.type == "triaged")
            .order_by(IncidentEvent.id.desc())
            .limit(1)
        )
        return dict(data or {})

    async def last_alert(self, service: str) -> datetime | None:
        result = await self.session.scalars(
            select(AlertSignalRow.received_at)
            .join(Incident)
            .where(func.lower(func.trim(Incident.service)) == service)
            .order_by(AlertSignalRow.received_at.desc())
            .limit(1)
        )

        return result.first()

    async def approval_window(self, service: str, fallback: int) -> int:
        value = await self.session.scalar(
            select(Application.approval_seconds).where(Application.service == service.strip().lower())
        )
        return effective_approval_window(value, fallback)

    async def save(
        self, app: Application, subject: str, version: int, approval_seconds: int | None, silence_minutes: int | None
    ) -> None:
        if app.version != version:
            raise ConflictError("Another editor saved a newer version. Reload the settings and review your changes.")
        fields = []
        for key, value in (("approval_seconds", approval_seconds), ("silence_minutes", silence_minutes)):
            if getattr(app, key) != value:
                setattr(app, key, value)
                fields.append(key)
        if fields:
            app.version += 1
            self.session.add(ConfigChange(app_id=app.id, version=app.version, actor=subject, fields=fields))

    async def changes(self, app_id: uuid.UUID) -> list[ConfigChange]:
        return list(
            await self.session.scalars(
                select(ConfigChange).where(ConfigChange.app_id == app_id).order_by(ConfigChange.version.desc()).limit(10)
            )
        )
