import asyncio
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx
from pydantic import BaseModel
from redis.exceptions import RedisError

from app.core.logging import get_logger
from app.core.settings import Settings
from app.db.console_models import Application
from app.integrations.ticketing.jira import valid_site
from app.services.guards import RedisGuards

log = get_logger(__name__)


class Check(BaseModel):
    section: str
    name: str
    status: str
    result: str
    checked_at: datetime | None = None


def inventory(settings: Settings) -> list[Check]:
    return [
        Check(
            section="alerts",
            name="Alert ingestion",
            status="Not Yet Checked",
            result="Inbound webhook. Delivery is observed from received alerts.",
        ),
        Check(
            section="telemetry",
            name="Logs and metrics",
            status="Not Configured",
            result="No telemetry source adapter is installed.",
        ),
        Check(
            section="ticketing",
            name="Ticketing",
            status="Not Configured" if settings.ticketing == "mock" else "Not Yet Checked",
            result="Mock ticketing adapter." if settings.ticketing == "mock" else "Jira Cloud project access.",
        ),
        Check(
            section="notifications",
            name="Notifications",
            status="Not Configured" if settings.notifier == "mock" else "Not Yet Checked",
            result="Logging adapter only."
            if settings.notifier == "mock"
            else f"{settings.notifier.title()} delivery has no read-only end-to-end test.",
        ),
        Check(section="triage", name="Shared job queue", status="Not Yet Checked", result="Redis queue connectivity."),
    ]


async def connectivity(
    settings: Settings, guards: RedisGuards, http: httpx.AsyncClient, app: Application, last: datetime | None
) -> dict[str, object]:
    checks = inventory(settings)
    now = datetime.now(UTC)
    if app.silence_minutes and (last is None or last < now - timedelta(minutes=app.silence_minutes)):
        checks[0].status = "Degraded"
        checks[0].result = "No alert received within the configured observation window."
    elif app.silence_minutes:
        checks[0].status = "Healthy"
        checks[0].result = "An alert was received within the configured observation window."
    checks[0].checked_at = now
    ticket, notification, queue = checks[2:]
    timed_out = False
    if settings.ticketing == "jira":
        ticket.checked_at = now
        site, project = settings.jira_site, settings.jira_project
        if not (
            site
            and valid_site(site)
            and project
            and project.isascii()
            and project.isalnum()
            and settings.jira_email
            and settings.jira_api_token
        ):
            ticket.status, ticket.result = "Degraded", "Incomplete Jira project or credentials."
        else:
            try:
                async with (
                    asyncio.timeout(3),
                    http.stream(
                        "GET",
                        f"{site.rstrip('/')}/rest/api/3/project/{quote(project)}",
                        auth=(settings.jira_email, settings.jira_api_token.get_secret_value()),
                        follow_redirects=False,
                    ) as response,
                ):
                    ticket.status, ticket.result = (
                        ("Healthy", "Configured project is readable.")
                        if response.status_code == 200
                        else ("Degraded", "Jira declined the project lookup.")
                    )
            except (TimeoutError, httpx.TimeoutException):
                timed_out = True
                ticket.status, ticket.result = "Unreachable", "Jira project lookup timed out."
            except httpx.RequestError:
                ticket.status, ticket.result = "Unreachable", "Could not reach the configured Jira site."
    if (settings.notifier == "slack" and not settings.slack_webhook_url) or (
        settings.notifier == "resend"
        and not (settings.resend_api_key and settings.resend_from_email and settings.resend_to_email)
    ):
        notification.status, notification.result, notification.checked_at = (
            "Degraded",
            "Notification settings are incomplete.",
            now,
        )
    queue.checked_at = now
    try:
        async with asyncio.timeout(2):
            if await guards.ping():
                queue.status, queue.result = "Healthy", "Redis answered PING."
            else:
                queue.status, queue.result = "Degraded", "Queue returned an unexpected response."
    except TimeoutError:
        timed_out = True
        queue.status, queue.result = "Unreachable", "Queue check timed out."
    except RedisError:
        queue.status, queue.result = "Unreachable", "Queue connection failed."
    for check in checks:
        if check.status in {"Degraded", "Unreachable"}:
            log.info("console_health_check_failed", application=str(app.id), integration=check.name, status=check.status)
    return {
        "state": "timed-out" if timed_out else "completed",
        "checked_at": now.isoformat(),
        "checks": [c.model_dump(mode="json") for c in checks],
    }
