"""Application boundary and operator journeys with real PostgreSQL/Redis and fake external providers."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.auth import hash_api_key
from app.api.deps import Container
from app.api.main import create_app
from app.api.routers.console_auth import SESSION, STATE
from app.db.console import ConsoleRepository
from app.db.console_models import Invitation
from app.db.session import transaction
from tests.integration.conftest import Worker
from tests.integration.test_workflow import DB_POOL, INGEST, _open

pytestmark = pytest.mark.integration
EMAIL = "alice@example.org"
MUTATE = {"X-Triage-Request": "console"}


@pytest.fixture
async def console_app(container: Container) -> AsyncIterator[FastAPI]:
    from pydantic import SecretStr

    container.settings = container.settings.model_copy(
        update={
            "dashboard_enabled": True,
            "console_google_client_id": "fixture",
            "console_google_client_secret": SecretStr("fixture"),
            "console_origin": "https://test",
        }
    )
    app = create_app(container.settings)
    app.state.container = container

    def google(req: httpx.Request) -> httpx.Response:
        if req.url.host == "oauth2.googleapis.com" and req.method == "POST":
            return httpx.Response(200, json={"access_token": "fixture-access"})
        assert req.url.host == "openidconnect.googleapis.com" and req.headers["authorization"] == "Bearer fixture-access"
        return httpx.Response(200, json={"sub": "123", "email": EMAIL, "email_verified": True, "name": "Alice"})

    async with AsyncClient(transport=httpx.MockTransport(google)) as http:
        container.http = http
        yield app


async def issue(container: Container, service: str, role: str = "editor", hours: int = 1) -> tuple[str, str]:
    code = str(uuid.uuid4())
    async with transaction(container.sessionmaker) as session:
        invite = Invitation(
            digest=hash_api_key(code),
            email=EMAIL,
            can_write=role != "read",
            can_configure=role == "editor",
            expires_at=datetime.now(UTC) + timedelta(hours=hours),
        )
        await ConsoleRepository(session).invite(invite, service, service.title())
        return str(invite.app_id), code


@pytest.fixture
async def human_client(console_app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=console_app), base_url="https://test") as client:
        assert (await client.get("/v1/console/me", headers=INGEST)).status_code == 401
        login = await client.get("/v1/console/auth/google", params={"destination": "view=profile"})
        assert login.status_code == 303
        state = parse_qs(urlsplit(login.headers["location"]).query)["state"][0]
        callback = "/v1/console/auth/callback"
        assert (await client.get(callback, params={"state": "wrong", "code": "fixture"})).status_code == 401
        success = await client.get(callback, params={"state": state, "code": "fixture"})
        assert success.status_code == 303 and success.headers["location"] == "/dashboard?view=profile"
        assert SESSION in client.cookies and STATE not in client.cookies
        assert (await client.get("/v1/incidents")).status_code == 401
        yield client


async def test_invitation_access_and_configuration(human_client: AsyncClient, container: Container) -> None:
    http = human_client
    assert (await http.get("/v1/console/me")).json()["applications"] == []
    expired = (await issue(container, "checkout", hours=-1))[1]
    assert (await http.post("/v1/console/redeem", headers=MUTATE, json={"code": expired})).status_code == 403
    path = "/v1/console/redeem"
    a, code = await issue(container, "checkout")
    b, view_code = await issue(container, "billing", "read")
    foreign, _ = await issue(container, "unrelated")
    assert (await http.post(path, json={"code": code})).status_code == 403
    for token in [code, view_code]:
        assert (await http.post(path, headers=MUTATE, json={"code": token})).status_code == 204
    assert (await http.post(path, headers=MUTATE, json={"code": code})).status_code == 403
    update = dict(version=1, approval_seconds=600, silence_minutes=20)
    base = f"/v1/console/apps/{a}"
    for endpoint in ["incidents", "health", "config", "stats"]:
        assert (await http.get(f"/v1/console/apps/{foreign}/{endpoint}")).status_code == 404
    assert (await http.put(f"/v1/console/apps/{b}/config", headers=MUTATE, json=update)).status_code == 403
    assert (await http.post(f"/v1/console/apps/{b}/health", headers=MUTATE)).status_code == 403
    assert (await http.put(base + "/config", headers=MUTATE, json={**update, "approval_seconds": 0})).status_code == 422
    too_long = {**update, "approval_seconds": container.settings.approval_ttl_seconds + 1}
    assert (await http.put(base + "/config", headers=MUTATE, json=too_long)).status_code == 400
    assert (await http.put(base + "/config", headers=MUTATE, json=update)).status_code == 204
    async with container.sessionmaker() as session:
        # A tighter deployment limit also applies to settings saved before the change.
        assert await ConsoleRepository(session).approval_window("checkout", 120) == 120
    assert (await http.put(base + "/config", headers=MUTATE, json=update)).status_code == 409
    config = (await http.get(base + "/config")).json()
    assert config["version"] == 2 and config["changes"][0]["actor"] == "google:123"
    assert set(config["changes"][0]["fields"]) == {"silence_minutes", "approval_seconds"}
    assert (await http.get(base + "/health")).json()["state"] == "idle"
    check = (await http.post(base + "/health", headers=MUTATE)).json()
    assert check["state"] == "completed" and check["checks"][0]["status"] == "Degraded" and check["last_alert"] is None
    assert (await http.get(base + "/health")).json() == check
    assert (await http.put("/v1/console/me", headers=MUTATE, json={"name": "Al"})).status_code == 204
    assert (await http.get("/v1/console/me")).json()["name"] == "Al"
    assert (await http.delete(base + "/membership", headers=MUTATE)).status_code == 204
    assert (await http.get(base + "/health")).status_code == 404
    assert (await http.post("/v1/console/logout", headers=MUTATE)).status_code == 204
    assert (await http.get("/v1/console/me")).status_code == 401


async def test_scoped_queue_stats_and_decision(
    human_client: AsyncClient, container: Container, client: AsyncClient, worker: Worker
) -> None:
    http = human_client
    a, code = await issue(container, "checkout")
    b, other = await issue(container, "billing", "read")
    for token in [code, other]:
        await http.post("/v1/console/redeem", headers=MUTATE, json={"code": token})
    base = f"/v1/console/apps/{a}"
    await http.put(base + "/config", headers=MUTATE, json={"version": 1, "approval_seconds": 121, "silence_minutes": None})
    incident_id = await _open(client, DB_POOL, title="Checkout pool exhausted")
    await worker.drain()
    detail = base + "/incidents/" + incident_id
    row = (await http.get(detail)).json()
    assert row["signals"] and row["events"] and row["analysis"]["proposed_action"]
    proposal = row["proposal"]
    assert (
        proposal["mode"] == "dry_run"
        and 0 < (datetime.fromisoformat(proposal["expires_at"]) - datetime.now(UTC)).total_seconds() <= 121
    )
    assert (await http.get(base + "/incidents", params={"q": incident_id})).json()["items"][0]["id"] == incident_id
    assert (await http.get(base + "/incidents", params={"q": "pool", "queue": True})).json()["items"][0]["id"] == incident_id
    dashboard = (await http.get("/v1/console/me")).json()
    checkout = next(card for card in dashboard["applications"] if card["name"] == "Checkout")
    assert checkout["counts"] == {"Open": 0, "Closed": 0, "In Progress": 1}
    stats = (await http.get(base + "/stats")).json()
    assert len(stats) == 7 and sum(day["In Progress"] for day in stats.values()) == 1
    foreign = f"/v1/console/apps/{b}/incidents/{incident_id}"
    assert (await http.get(foreign)).status_code == 404
    decision = {"decision": "approve", "approval_id": proposal["approval_id"]}
    assert (await http.post(foreign + "/approval", headers=MUTATE, json=decision)).status_code == 403
    assert (await http.post(detail + "/approval", headers=MUTATE, json={**decision, "decision": "reject"})).status_code == 400
    assert (await http.post(detail + "/approval", headers=MUTATE, json=decision)).status_code == 200
    assert (await http.post(detail + "/approval", headers=MUTATE, json=decision)).status_code == 409
