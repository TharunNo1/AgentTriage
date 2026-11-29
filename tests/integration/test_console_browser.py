"""Chrome runs the real console and API; only the external Google provider is a fixture."""

import asyncio
import re
import socket
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from httpx import AsyncClient

from app.api.deps import Container
from tests.integration.conftest import Worker
from tests.integration.test_console import MUTATE, console_app, issue  # noqa: F401
from tests.integration.test_workflow import DB_POOL, _open

pw = pytest.importorskip("playwright.async_api", reason="Install the browser dependency group to run Chrome journeys")
pytestmark = pytest.mark.integration
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


@pytest.fixture
async def origin(console_app: FastAPI, container: Container) -> AsyncIterator[str]:  # noqa: F811
    frontend = FRONTEND

    @console_app.get("/dashboard")
    async def shell() -> FileResponse:
        return FileResponse(frontend / "index.html")

    console_app.mount("/dashboard/assets", StaticFiles(directory=frontend / "assets"))
    # Exercise the same browser security policy the standalone image applies.
    policy = (frontend / "default.conf.template").read_text().split('Content-Security-Policy "')[1].split('"')[0]

    @console_app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        location = response.headers.get("location", "")
        if location.startswith("https://accounts.google.com/o/oauth2/v2/auth?"):
            response.headers["location"] = "/fixture-consent?" + urlsplit(location).query
        response.headers["Content-Security-Policy"] = policy
        return response

    @console_app.get("/fixture-consent")
    async def consent(state: str) -> RedirectResponse:
        return RedirectResponse("/v1/console/auth/callback?" + urlencode({"state": state, "code": "fixture"}))

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = f"http://localhost:{sock.getsockname()[1]}"
        container.settings = container.settings.model_copy(update={"console_origin": address})
        config = uvicorn.Config(console_app, lifespan="off", access_log=False, log_level="warning", timeout_graceful_shutdown=3)
        config.load()
        server = uvicorn.Server(config)
        server.lifespan = config.lifespan_class(config)
        await server.startup(sockets=[sock])
        try:
            yield address
        finally:
            await server.shutdown()


@pytest.fixture
async def page(origin: str) -> AsyncIterator[pw.Page]:
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome")
        page = await browser.new_page(viewport={"width": 360, "height": 800}, reduced_motion="reduce")

        await page.add_init_script("""window.consolePerf = { shift: 0, longestEvent: 0, sources: [] };
          new PerformanceObserver(list => { for (const e of list.getEntries()) if (!e.hadRecentInput)
            { window.consolePerf.shift += e.value; window.consolePerf.sources.push([e.value,
              ...e.sources.map(s => [s.node?.nodeName, s.node?.id, s.previousRect.y, s.currentRect.y])]); }
          }).observe({ type: 'layout-shift', buffered: true });
          new PerformanceObserver(list => { for (const e of list.getEntries())
            window.consolePerf.longestEvent = Math.max(window.consolePerf.longestEvent,e.duration);
          }).observe({ type: 'event', buffered: true, durationThreshold: 16 });""")
        try:
            yield page
        finally:
            await browser.close()


async def key_activate(page: pw.Page, control: pw.Locator) -> None:
    for _ in range(80):
        await page.keyboard.press("Tab")
        if await control.evaluate("el => el === document.activeElement"):
            await page.keyboard.press("Enter")
            return
    pytest.fail("Control was unreachable in the tab order")


async def sign_in(page: pw.Page, origin: str, dest: str = "") -> None:
    await page.goto(origin + "/dashboard" + dest)
    google = page.get_by_role("link", name="Continue with Google")
    await pw.expect(google).to_be_visible()
    await key_activate(page, google)
    await pw.expect(page.get_by_role("button", name="Sign out")).to_be_visible()


async def redeem(page: pw.Page, code: str) -> None:
    await page.get_by_label("Invitation code").fill(code)
    await page.get_by_role("button", name="Redeem invitation").press("Enter")
    await pw.expect(page.get_by_role("heading", name="Applications", exact=True)).to_be_visible()


async def test_mobile_keyboard_incident_journey(
    page: pw.Page, origin: str, container: Container, client: AsyncClient, worker: Worker, record_property
) -> None:
    app_id, code = await issue(container, "checkout")
    title = "Checkout " + "connection" * 24
    ident = await _open(client, DB_POOL, title=title)
    await worker.drain()
    await sign_in(page, origin)
    await redeem(page, code)
    await key_activate(page, page.get_by_role("link", name="Checkout", exact=False))
    await pw.expect(page.get_by_role("heading", name="Your Queue")).to_be_visible()
    await pw.expect(page.get_by_role("link", name=title, exact=False)).to_be_visible()
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await key_activate(page, page.get_by_role("link", name="Incident Search"))
    await page.get_by_label("Incident number or title").press_sequentially(ident)
    await page.get_by_label("Incident number or title").press("Enter")
    await pw.expect(page).to_have_url(re.compile("q=" + ident))
    await page.reload()
    await pw.expect(page.get_by_label("Incident number or title")).to_have_value(ident)
    await key_activate(page, page.get_by_role("link", name=title, exact=False))
    await pw.expect(page.get_by_role("heading", name="Audit timeline")).to_be_visible()
    await page.go_back()
    await pw.expect(page.get_by_label("Incident number or title")).to_have_value(ident)
    await page.go_forward()
    await pw.expect(page.get_by_label("Decision", exact=True)).to_be_visible()
    await page.get_by_label("Decision", exact=True).focus()
    await page.keyboard.press("a")
    await key_activate(page, page.get_by_role("button", name="Submit decision"))
    await pw.expect(page.get_by_role("status")).to_have_text("Decision recorded.")
    perf = await page.evaluate("window.consolePerf")
    record_property("chrome_layout_shift", perf["shift"])
    record_property("chrome_longest_event_ms", perf["longestEvent"])
    assert perf["shift"] < 0.1, perf["sources"]
    assert perf["longestEvent"] < 200
    await page.get_by_role("link", name="Incident Stats").click()
    await pw.expect(page.get_by_role("table")).to_be_visible()
    assert await page.get_by_role("row").count() == 8
    # Chrome session cookies authorize only console routes.
    assert (await page.request.get(origin + "/v1/incidents/" + ident)).status == 401
    assert app_id in page.url


async def test_stale_proposal_and_permissions(
    page: pw.Page, origin: str, container: Container, client: AsyncClient, worker: Worker
) -> None:
    a, code = await issue(container, "checkout")
    b, view = await issue(container, "billing", "read")
    ident = await _open(client, DB_POOL)
    await worker.drain()
    dest = "?app=" + a + "&view=incident&id=" + ident
    await sign_in(page, origin, dest)
    await pw.expect(page.get_by_role("heading", name="Application unavailable")).to_be_visible()
    await page.get_by_label("Invitation code").fill(code)
    await page.get_by_role("button", name="Redeem invitation").click()
    await pw.expect(page.get_by_role("heading", name="Audit timeline")).to_be_visible()
    assert page.url == origin + "/dashboard" + dest
    assert (await page.request.post(origin + "/v1/console/redeem", headers=MUTATE, data={"code": view})).status == 204
    await page.get_by_role("button", name="Sign out").click()
    await pw.expect(page.get_by_role("link", name="Continue with Google")).to_be_visible()
    await sign_in(page, origin, dest)
    await pw.expect(page.get_by_role("heading", name="Pending approval")).to_be_visible()
    path = origin + f"/v1/console/apps/{a}/incidents/{ident}"
    proposal = (await (await page.request.get(path)).json())["proposal"]
    assert (
        await page.request.post(
            path + "/approval", headers=MUTATE, data={"decision": "approve", "approval_id": proposal["approval_id"]}
        )
    ).status == 200
    await page.get_by_label("Decision", exact=True).select_option("approve")
    await page.get_by_role("button", name="Submit decision").click()
    await pw.expect(page.get_by_role("status")).to_contain_text("already decided")
    await pw.expect(page.get_by_role("heading", name="Pending approval")).to_have_count(0)
    await page.goto(origin + "/dashboard?app=" + b + "&view=config")
    await pw.expect(page.get_by_role("heading", name="Configuration", exact=True)).to_be_visible()
    await pw.expect(page.get_by_role("button", name="Review changes")).to_have_count(0)
    assert (await page.request.get(origin + f"/v1/console/apps/{b}/incidents/{ident}")).status == 404
    await page.set_viewport_size({"width": 1280, "height": 800})
    await page.get_by_role("link", name="Profile").click()
    # Identify the membership by its application heading.
    billing = page.locator("section.panel").filter(has=page.get_by_role("heading", name="Billing"))
    remove = billing.get_by_role("button", name="Remove my access")
    await remove.click()
    await page.get_by_role("button", name="Cancel").click()
    await pw.expect(remove).to_be_focused()
    await remove.click()
    await page.get_by_role("button", name="Remove access", exact=True).click()
    await pw.expect(page.get_by_role("heading", name="Checkout")).to_be_visible()
    await pw.expect(billing).to_have_count(0)
    assert (await page.request.get(origin + f"/v1/console/apps/{b}/config")).status == 404


async def test_health_and_configuration_conflicts(page: pw.Page, origin: str, container: Container, monkeypatch) -> None:
    a, code = await issue(container, "checkout")
    await sign_in(page, origin)
    await redeem(page, code)
    await page.goto(origin + f"/dashboard?app={a}&view=health")
    run = page.get_by_role("button", name="Run connectivity checks")
    await run.click()
    await pw.expect(page.get_by_role("status")).to_have_text("Connectivity checks completed.")
    started, finish = asyncio.Event(), asyncio.Event()

    async def slow_queue():
        started.set()
        await finish.wait()
        raise TimeoutError

    monkeypatch.setattr(container.guards, "ping", slow_queue)
    await run.click()
    await asyncio.wait_for(started.wait(), timeout=5)
    await pw.expect(page.get_by_role("status")).to_contain_text("pending")
    await pw.expect(page.get_by_text("Redis answered PING.")).to_be_visible()
    finish.set()
    await pw.expect(page.get_by_role("status")).to_contain_text("timeout")
    await page.get_by_role("link", name="View settings").first.click()
    silence = page.get_by_label("Alert silence threshold (minutes)")
    await silence.fill("0")
    await page.get_by_role("button", name="Review changes").click()
    assert not await silence.evaluate("el => el.checkValidity()")
    await silence.fill("30")
    await page.get_by_role("button", name="Review changes").click()
    dialog = page.get_by_role("dialog")
    await pw.expect(dialog).to_be_visible()
    await page.keyboard.press("Escape")
    await pw.expect(dialog).to_have_count(0)
    await pw.expect(page.get_by_role("button", name="Review changes")).to_be_focused()
    await page.get_by_role("button", name="Review changes").click()
    assert (
        await page.request.put(
            origin + f"/v1/console/apps/{a}/config",
            headers=MUTATE,
            data={"version": 1, "approval_seconds": 700, "silence_minutes": None},
        )
    ).status == 204
    await page.get_by_role("button", name="Save changes").click()
    await pw.expect(page.get_by_role("status")).to_contain_text("newer version")
    await pw.expect(silence).to_have_value("30")
    await page.get_by_role("button", name="Reload latest settings").click()
    await pw.expect(page.get_by_label("Approval window (seconds)")).to_have_value("700")
    await silence.fill("30")
    await page.get_by_role("button", name="Review changes").click()
    await page.get_by_role("button", name="Save changes").click()
    await pw.expect(page.get_by_role("status")).to_contain_text("Settings saved")
    await page.get_by_role("link", name="Open Application Health").click()
    await run.click()
    await pw.expect(page.get_by_text("No alert received within the configured observation window.")).to_be_visible()
