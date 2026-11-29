import base64
import hashlib
import secrets
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, SecretStr, ValidationError

from app.api.auth import hash_api_key
from app.api.deps import ContainerDep
from app.core.errors import DomainError, ForbiddenError, RateLimitedError, UnauthorizedError
from app.db.console import ConsoleRepository
from app.db.console_models import Person
from app.db.session import transaction

router = APIRouter(prefix="/v1/console", tags=["operator console"])
SESSION = "__Host-triage-session"
STATE = "__Host-triage-state"
CALLBACK = "/v1/console/auth/callback"


@dataclass(frozen=True)
class Identity:
    subject: str
    email: str


class GoogleIdentity(BaseModel):
    sub: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=254)
    email_verified: bool
    name: str = ""


class NameUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"\S")


class Redeem(BaseModel):
    code: SecretStr = Field(min_length=10, max_length=128)


def session_key(token: str) -> str:
    return f"session:{hash_api_key(token)}"


def google_callback(container: ContainerDep) -> str:
    settings = container.settings
    origin = settings.console_origin or ""
    parts = urlsplit(origin)
    if not (
        settings.console_google_client_id
        and settings.console_google_client_secret
        and parts.hostname
        and (parts.scheme == "https" or (parts.scheme == "http" and parts.hostname == "localhost"))
        and not parts.username
        and not parts.path.strip("/")
        and not parts.query
        and not parts.fragment
    ):
        raise DomainError("Google sign-in is unavailable. Contact the deployment administrator.")
    return origin.rstrip("/") + CALLBACK


@router.get("/auth/google")
async def start(container: ContainerDep, destination: Annotated[str, Query(max_length=2048)] = "") -> RedirectResponse:
    try:
        callback = google_callback(container)
    except DomainError:
        return RedirectResponse("/dashboard?signin=unavailable", 303)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    await container.guards.console_put(f"state:{hash_api_key(state)}", {"verifier": verifier, "destination": destination}, 600)
    params = dict(
        client_id=container.settings.console_google_client_id,
        redirect_uri=callback,
        response_type="code",
        scope="openid email profile",
        state=state,
        code_challenge=challenge,
        code_challenge_method="S256",
    )
    response = RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params), 303)
    response.set_cookie(STATE, state, max_age=600, secure=True, httponly=True, samesite="lax")
    return response


@router.get("/auth/callback")
async def finish(
    request: Request,
    container: ContainerDep,
    state: Annotated[str, Query(max_length=128)] = "",
    code: Annotated[str, Query(max_length=2048)] = "",
) -> RedirectResponse:
    cookie = request.cookies.get(STATE)
    if not cookie or not state.isascii() or not secrets.compare_digest(cookie.encode(), state.encode()):
        raise UnauthorizedError("This sign-in has expired. Return to the console and sign in again.")
    pending = await container.guards.console_get(f"state:{hash_api_key(state)}", consume=True)
    if not pending or not code:
        return RedirectResponse("/dashboard?signin=retry", 303)
    settings = container.settings
    callback = google_callback(container)
    assert container.http is not None and settings.console_google_client_secret is not None
    try:
        tokens = await container.http.post(
            "https://oauth2.googleapis.com/token",
            data=dict(
                code=code,
                grant_type="authorization_code",
                client_id=settings.console_google_client_id,
                client_secret=settings.console_google_client_secret.get_secret_value(),
                redirect_uri=callback,
                code_verifier=pending["verifier"],
            ),
        )
        tokens.raise_for_status()
        access = tokens.json()["access_token"]
        profile = await container.http.get(
            "https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": f"Bearer {access}"}
        )
        profile.raise_for_status()
        google = GoogleIdentity.model_validate(profile.json())
    except (httpx.HTTPError, ValueError, KeyError, ValidationError):
        return RedirectResponse("/dashboard?signin=retry", 303)
    if not google.email_verified:
        raise ForbiddenError("A verified Google email is required")
    async with transaction(container.sessionmaker) as session:
        await ConsoleRepository(session).register(google.sub, (google.name.strip() or google.email)[:100])
    token = secrets.token_urlsafe(32)
    await container.guards.console_put(session_key(token), {"subject": google.sub, "email": google.email.casefold()}, 28800)
    query = urlencode(parse_qsl(pending["destination"]))
    response = RedirectResponse("/dashboard" + ("?" + query if query else ""), 303)
    response.delete_cookie(STATE, secure=True, httponly=True, samesite="lax")
    response.set_cookie(SESSION, token, secure=True, httponly=True, samesite="lax", max_age=28800)
    return response


async def current_identity(request: Request, container: ContainerDep) -> Identity:
    if request.method not in {"GET", "HEAD"} and request.headers.get("X-Triage-Request") != "console":
        raise ForbiddenError("Console request header required")
    token = request.cookies.get(SESSION, "")
    record = await container.guards.console_get(session_key(token)) if 0 < len(token) <= 128 else None
    if not record:
        raise UnauthorizedError("Sign in to the operator console")
    return Identity(**record)


Human = Annotated[Identity, Depends(current_identity)]


@router.get("/me")
async def me(container: ContainerDep, human: Human) -> dict[str, object]:
    async with container.sessionmaker() as session:
        person = await session.get(Person, human.subject)
        if person is None:
            raise UnauthorizedError("Session unavailable")
        return dict(name=person.name, email=human.email, applications=await ConsoleRepository(session).dashboard(human.subject))


@router.put("/me", status_code=204)
async def rename(container: ContainerDep, human: Human, body: NameUpdate) -> None:
    async with transaction(container.sessionmaker) as session:
        person = await session.get(Person, human.subject, with_for_update=True)
        if person is None:
            raise UnauthorizedError("Session unavailable")
        person.name = body.name.strip()


@router.post("/redeem", status_code=204)
async def redeem(container: ContainerDep, human: Human, body: Redeem) -> None:
    if not await container.guards.allow_request(f"invite:{human.subject}", 20):
        raise RateLimitedError("Too many attempts. Try again in a minute.")
    async with transaction(container.sessionmaker) as session:
        await ConsoleRepository(session).redeem(human.subject, human.email, hash_api_key(body.code.get_secret_value()))


@router.post("/logout")
async def logout(request: Request, container: ContainerDep, human: Human) -> Response:
    await container.guards.console_get(session_key(request.cookies[SESSION]), consume=True)
    response = Response(status_code=204)
    response.delete_cookie(SESSION, secure=True, httponly=True, samesite="lax")
    return response
