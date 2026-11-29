"""Bearer-token authentication and role-based authorization for the BFF.

Design rules (see ADR-0005):

* **Tenant comes from the token, never the request body.** A client cannot widen its own
  scope by editing JSON; every store query is keyed on ``Principal.tenant_id``.
* **Roles gate capabilities.** ``field_agent`` may summarize, query RAG and start agent runs;
  only ``supervisor`` may list or decide pending approvals.
* **Separation of duties.** A supervisor cannot approve a run they initiated.
* **Algorithm pinned.** Only the configured algorithm is accepted (no ``alg=none`` or
  HS/RS confusion). ``exp``, ``iat``, ``sub``, ``iss`` and ``aud`` are mandatory.

The POC verifies HS256 with a shared secret so it runs offline. In production the BFF
would verify RS256/ES256 tokens against the IdP's JWKS endpoint; only ``_decode`` changes.
"""

import time
from collections.abc import Callable, Iterable
from typing import Annotated, Final, Literal

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from field_ops_bff.config import AppSettings
from field_ops_bff.telemetry import annotate_principal

Role = Literal["field_agent", "supervisor"]
ROLES: Final[frozenset[str]] = frozenset({"field_agent", "supervisor"})

_bearer = HTTPBearer(auto_error=False)


class Principal(BaseModel):
    """Authenticated caller identity derived solely from a verified token."""

    model_config = ConfigDict(frozen=True)

    subject: str = Field(min_length=1, max_length=128)
    tenant_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    roles: frozenset[Role]

    def has_role(self, role: Role) -> bool:
        return role in self.roles


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _decode(token: str, settings: AppSettings) -> dict[str, object]:
    secret = settings.require_auth_secret()
    return jwt.decode(
        token,
        secret,
        algorithms=[settings.auth_jwt_algorithm],
        audience=settings.auth_audience,
        issuer=settings.auth_issuer,
        leeway=settings.auth_clock_skew_seconds,
        options={"require": ["exp", "iat", "sub", "iss", "aud"]},
    )


def principal_from_token(token: str, settings: AppSettings) -> Principal:
    """Verify a bearer token and map its claims to a ``Principal`` (raises 401)."""
    try:
        claims = _decode(token, settings)
    except jwt.ExpiredSignatureError as exc:
        raise _unauthorized("Token expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise _unauthorized("Invalid token.") from exc

    raw_roles = claims.get("roles", [])
    if not isinstance(raw_roles, list):
        raise _unauthorized("Invalid token claims.")
    try:
        return Principal(
            subject=str(claims["sub"]),
            tenant_id=str(claims.get("tenant_id", "")),
            roles=frozenset(r for r in raw_roles if r in ROLES),
        )
    except ValidationError as exc:
        raise _unauthorized("Invalid token claims.") from exc


def mint_token(
    settings: AppSettings,
    *,
    subject: str,
    tenant_id: str,
    roles: Iterable[Role],
    ttl_seconds: int = 3600,
    now: int | None = None,
) -> str:
    """Issue a token signed with the BFF's dev secret (tests and local demos only)."""
    issued = int(time.time()) if now is None else now
    payload = {
        "sub": subject,
        "tenant_id": tenant_id,
        "roles": sorted(set(roles)),
        "iss": settings.auth_issuer,
        "aud": settings.auth_audience,
        "iat": issued,
        "exp": issued + ttl_seconds,
    }
    secret = settings.require_auth_secret()
    return jwt.encode(payload, secret, algorithm=settings.auth_jwt_algorithm)


async def get_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    """FastAPI dependency: authenticate the caller or fail with 401."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Missing bearer token.")
    settings: AppSettings = request.app.state.settings
    principal = principal_from_token(credentials.credentials, settings)
    request.state.principal = principal
    server_span = getattr(request.state, "server_span", None)
    if server_span is not None:
        annotate_principal(server_span, subject=principal.subject, tenant_id=principal.tenant_id)
    return principal


def require_role(role: Role) -> Callable[[Principal], Principal]:
    """FastAPI dependency factory: authenticated caller must hold ``role`` (else 403)."""

    async def _dep(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if not principal.has_role(role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role}' required.",
            )
        return principal

    return _dep


AnyPrincipal = Annotated[Principal, Depends(get_principal)]
FieldAgent = Annotated[Principal, Depends(require_role("field_agent"))]
Supervisor = Annotated[Principal, Depends(require_role("supervisor"))]
