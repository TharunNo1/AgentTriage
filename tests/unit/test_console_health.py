import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import SecretStr

from app.core.settings import Settings
from app.db.console import bucket
from app.db.console_models import Application
from app.domain.models import IncidentStatus
from app.services.console_health import connectivity


def test_all_workflow_states_have_a_console_bucket() -> None:
    assert {s.value: bucket(s) for s in IncidentStatus} == {
        "NEW": "Open",
        "ESCALATED": "Open",
        "TRIAGING": "In Progress",
        "AWAITING_APPROVAL": "In Progress",
        "REMEDIATING": "In Progress",
        "VERIFYING": "In Progress",
        "MANUAL": "In Progress",
        "RESOLVED": "Closed",
        "SUPPRESSED": "Closed",
    }


@pytest.mark.parametrize(
    ("scenario", "status", "state"),
    [
        ("ok", "Healthy", "completed"),
        ("denied", "Degraded", "completed"),
        ("redirect", "Degraded", "completed"),
        ("timeout", "Unreachable", "timed-out"),
        ("offline", "Unreachable", "completed"),
        ("invalid_site", "Degraded", "completed"),
    ],
)
async def test_bounded_jira_read_and_passive_notifications(scenario: str, status: str, state: str) -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://test@localhost/test",
        ticketing="jira",
        jira_site="https://example.atlassian.net" if scenario != "invalid_site" else "https://other.example",
        jira_project="OPS",
        jira_email="bot@example.org",
        jira_api_token=SecretStr("fixture-secret"),
        notifier="slack",
        slack_webhook_url=SecretStr("fixture-destination"),
    )
    calls = []

    def jira(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if scenario == "timeout":
            raise httpx.ReadTimeout("private diagnostic")
        if scenario == "offline":
            raise httpx.ConnectError("private diagnostic")
        return httpx.Response(
            {"ok": 200, "denied": 403, "redirect": 302}[scenario],
            headers={"location": "https://unused.example"},
            text="private diagnostic",
        )

    app = Application(id=uuid.uuid4(), service="checkout", name="Checkout", silence_minutes=30)
    async with httpx.AsyncClient(transport=httpx.MockTransport(jira)) as http:
        result = await connectivity(settings, AsyncMock(), http, app, datetime.now(UTC))
    assert calls == ([] if scenario == "invalid_site" else [("GET", "https://example.atlassian.net/rest/api/3/project/OPS")])
    assert result["state"] == state
    assert result["checks"][0]["status"] == "Healthy"
    assert result["checks"][2]["status"] == status
    assert result["checks"][3]["status"] == "Not Yet Checked"
    assert all(secret not in str(result) for secret in ("private diagnostic", "fixture-secret", "fixture-destination"))
