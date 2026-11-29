import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import ContainerDep
from app.api.routers.console_auth import Human
from app.api.schemas import ApprovalDecision, EventOut, IncidentOut, IncidentPage, OperatorTransition
from app.core.errors import DomainError, RateLimitedError
from app.db.console import ConsoleRepository, effective_approval_window
from app.db.repositories import ApprovalRepository, EventRepository, IncidentRepository
from app.db.session import transaction
from app.domain.models import IncidentStatus
from app.services.console_health import connectivity, inventory

router = APIRouter(prefix="/v1/console/apps/{app_id}", tags=["application workspace"])


class ConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int = Field(ge=1)
    approval_seconds: int | None = Field(ge=60, le=86400)
    silence_minutes: int | None = Field(ge=1, le=10080)


class ReviewedDecision(ApprovalDecision):
    approval_id: uuid.UUID


@router.delete("/membership", status_code=204)
async def leave(app_id: uuid.UUID, container: ContainerDep, human: Human) -> None:
    async with transaction(container.sessionmaker) as session:
        _, member = await ConsoleRepository(session).access(app_id, human.subject, lock=True)
        await session.delete(member)


@router.get("/incidents")
async def incidents(
    app_id: uuid.UUID,
    container: ContainerDep,
    human: Human,
    q: Annotated[str, Query(max_length=255)] = "",
    status: IncidentStatus | None = None,
    queue: bool = False,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> IncidentPage:
    async with container.sessionmaker() as session:
        repo = ConsoleRepository(session)
        app, member = await repo.access(app_id, human.subject)
        try:
            rows, next_cursor = await repo.page(
                app.service,
                q=q.strip(),
                status=status,
                cursor=cursor,
                assignee=f"google:{human.subject}" if queue else None,
                review=member.can_write,
            )
        except ValueError as exc:
            raise DomainError("Invalid incident cursor") from exc
        return IncidentPage(items=[IncidentOut.model_validate(r) for r in rows], next_cursor=next_cursor)


@router.get("/stats")
async def stats(
    app_id: uuid.UUID, container: ContainerDep, human: Human, days: Annotated[int, Query(ge=1, le=90)] = 7
) -> dict[str, dict[str, int]]:
    async with container.sessionmaker() as session:
        repo = ConsoleRepository(session)
        app, _ = await repo.access(app_id, human.subject)
        return await repo.stats(app.service, days)


@router.get("/incidents/{incident_id}")
async def detail(
    app_id: uuid.UUID, incident_id: uuid.UUID, container: ContainerDep, human: Human, after: Annotated[int, Query(ge=0)] = 0
) -> dict[str, object]:
    async with container.sessionmaker() as session:
        repo = ConsoleRepository(session)
        app, _ = await repo.access(app_id, human.subject)
        incident = await repo.incident(app.service, incident_id)
        events = await EventRepository(session).for_incident(incident.id, after_id=after, limit=101)
        signals = await IncidentRepository(session).recent_signals(incident.id)
        proposal = await ApprovalRepository(session).pending_proposal(incident.id)
        pending = None
        if proposal and proposal[0].expires_at > datetime.now(UTC):
            approval, action = proposal
            pending = dict(
                approval_id=approval.id,
                expires_at=approval.expires_at,
                action=action.action_type,
                target=action.params,
                rationale=action.rationale,
                mode=container.settings.remediation_mode,
            )
        return dict(
            incident=IncidentOut.model_validate(incident),
            events=[EventOut.model_validate(e) for e in events[:100]],
            more_events=len(events) > 100,
            signals=[dict(title=s.title, source=s.source, received_at=s.received_at, status=s.status) for s in signals],
            proposal=pending,
            analysis=await repo.analysis(incident.id),
        )


@router.post("/incidents/{incident_id}/approval")
async def decide(
    app_id: uuid.UUID, incident_id: uuid.UUID, container: ContainerDep, human: Human, body: ReviewedDecision
) -> IncidentOut:
    incident = await container.workflow.decide_approval(
        incident_id,
        approve=body.decision == "approve",
        approval_id=body.approval_id,
        actor=f"google:{human.subject}",
        note=body.note,
        reason=body.reason,
        membership=(app_id, human.subject),
    )
    return IncidentOut.model_validate(incident)


@router.post("/incidents/{incident_id}/transition")
async def transition(
    app_id: uuid.UUID, incident_id: uuid.UUID, container: ContainerDep, human: Human, body: OperatorTransition
) -> IncidentOut:
    row = await container.workflow.operator_transition(
        incident_id, body.status, actor=f"google:{human.subject}", note=body.note, membership=(app_id, human.subject)
    )
    return IncidentOut.model_validate(row)


@router.get("/config")
async def config(app_id: uuid.UUID, container: ContainerDep, human: Human) -> dict[str, object]:
    async with container.sessionmaker() as session:
        repo = ConsoleRepository(session)
        app, _ = await repo.access(app_id, human.subject)
        changes = await repo.changes(app_id)
        s = container.settings
        return dict(
            version=app.version,
            approval_seconds=app.approval_seconds,
            silence_minutes=app.silence_minutes,
            approval_default=s.approval_ttl_seconds,
            effective_approval_seconds=effective_approval_window(app.approval_seconds, s.approval_ttl_seconds),
            mode=s.remediation_mode,
            agent=s.triage_agent,
            ticketing=s.ticketing,
            notifications=s.notifier,
            service=app.service,
            alert_sources=["Alertmanager", "Google Cloud Monitoring", "Generic webhook"],
            ticket_credential=bool(s.jira_api_token) if s.ticketing == "jira" else False,
            notification_credential=bool(s.slack_webhook_url if s.notifier == "slack" else s.resend_api_key)
            if s.notifier != "mock"
            else False,
            changes=[dict(actor=c.actor, fields=c.fields, at=c.changed_at, version=c.version) for c in changes],
        )


@router.put("/config", status_code=204)
async def save_config(app_id: uuid.UUID, container: ContainerDep, human: Human, body: ConfigUpdate) -> None:
    async with transaction(container.sessionmaker) as session:
        repo = ConsoleRepository(session)
        app, _ = await repo.access(app_id, human.subject, configure=True, lock=True)
        limit = container.settings.approval_ttl_seconds
        if body.approval_seconds is not None and body.approval_seconds > limit:
            raise DomainError(f"The deployment limits approval windows to {limit} seconds")
        await repo.save(app, f"google:{human.subject}", body.version, body.approval_seconds, body.silence_minutes)


@router.get("/health")
async def health(app_id: uuid.UUID, container: ContainerDep, human: Human) -> dict[str, object]:
    async with container.sessionmaker() as session:
        repo = ConsoleRepository(session)
        app, _ = await repo.access(app_id, human.subject)
        snapshot = app.health or {"state": "idle", "checks": [c.model_dump() for c in inventory(container.settings)]}
        return {**snapshot, "last_alert": await repo.last_alert(app.service)}


@router.post("/health")
async def run_health(app_id: uuid.UUID, container: ContainerDep, human: Human) -> dict[str, object]:
    async with transaction(container.sessionmaker) as session:
        repo = ConsoleRepository(session)
        app, _ = await repo.access(app_id, human.subject, write=True, lock=True)
        if not await container.guards.allow_request(f"checks:{app_id}", 6):
            raise RateLimitedError("Checks ran several times this minute. Try again shortly.")
        last = await repo.last_alert(app.service)
        assert container.http is not None
        app.health = await connectivity(container.settings, container.guards, container.http, app, last)
        return {**app.health, "last_alert": last}
