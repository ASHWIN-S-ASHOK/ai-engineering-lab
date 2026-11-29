# ADR-0005: Token-Bound Tenancy, Role-Gated Approvals, and Separation of Duties in the BFF

**Status:** `Accepted`  
**Date:** `2026-11-29`  
**Scope:** `06-ai-system-architecture/poc-01-field-ops-ai-bff`  
**Supersedes:** The "assume an upstream gateway validates JWTs" note in the BFF README  
**Related ADRs:** [ADR-0002](./adr-0002-hybrid-retrieval-and-local-vector-store.md), [ADR-0003](./adr-0003-hitl-approval-state-machine.md)

---

## 1. Context & Problem Statement

The first version of the capstone BFF had no authentication of its own:

- `tenant_id` was a **request-body field** (`/v1/summarize`, `/v1/rag/query`, `/v1/agent/runs`) or a
  **query parameter** (`/v1/agent/approvals/pending`). Any caller could read any tenant's RAG corpus
  or pending refunds just by changing a string. The "tenant isolation" was really the client
  choosing its own tenant.
- `/v1/agent/runs/{id}/resume` accepted a free-text `reviewer` field. **Anyone who could reach the
  endpoint could approve a refund.** That undid the HITL gate from ADR-0003.
- `GET /v1/agent/runs/{id}` returned any run to any caller.

Documenting OWASP LLM03:2026 (Excessive Agency) and LLM09:2026 (cross-tenant vector retrieval) as
controlled while shipping this would not hold up in review.

---

## 2. Decision Drivers

1. **Tenant is an identity attribute, not input.** It must come from a verified credential.
2. **Least privilege.** The people who start agent runs are not the people who approve money moving.
3. **Separation of duties.** One identity must not both request and approve a mutating action.
4. **Fail closed.** A misconfigured deployment must refuse to start rather than run unauthenticated.
5. **Offline-testable.** The test suite must cover every negative path without a live IdP.

---

## 3. Considered Options

### Option A: Trust an upstream API gateway to inject `X-Tenant-ID` / `X-User` headers
- **Pros:** Zero auth code in the BFF.
- **Cons:** The BFF becomes a confused deputy whenever it is reachable by any other path, such as
  a sidecar, a misrouted ingress, or local port-forwarding. You can't unit-test the policy. Header
  spoofing means a single configuration slip exposes everything.

### Option B: Verify signed bearer tokens in the BFF and derive tenant + roles from claims *(Chosen)*
- **Pros:** Defence in depth even behind a gateway. The policy lives in code and is covered by tests.
  The same code works with any OIDC IdP.
- **Cons:** Token verification on every request (cheap: HMAC or one cached JWKS key). Key rotation
  must be handled.

### Option C: Session cookies + server-side session store
- **Cons:** Poor fit for native Android clients and service-to-service calls. Adds a stateful
  dependency.

---

## 4. Decision

Adopt **Option B**:

| Rule | Implementation |
| --- | --- |
| Verify every non-health request | `auth.get_principal` FastAPI dependency; `401` + `WWW-Authenticate: Bearer` on failure |
| Pin algorithm, require claims | `jwt.decode(..., algorithms=[configured], options={"require": ["exp","iat","sub","iss","aud"]})`, so `alg=none` and HS/RS confusion are rejected |
| Tenant from token only | Request models use `extra="forbid"`; sending `tenant_id` returns `422`. Services read `principal.tenant_id` |
| Role matrix | `field_agent`: summarize, RAG, start run · `supervisor`: list/decide approvals · any role: read own-tenant run |
| Separation of duties | `resume_run` raises `403` if `run.initiated_by == reviewer.subject` |
| No cross-tenant enumeration | Foreign run IDs return `404`, not `403` |
| Unscoped listing removed | `SqliteBffStore.list_pending_runs(tenant_id=...)` requires a tenant |
| Reviewer identity is non-repudiable | Audit entry stores `reviewer` = token `sub` and `reviewer_roles`; free-text `reviewer` field removed |
| Fail closed | `create_app()` calls `settings.require_auth_secret()`; secrets < 32 chars refuse to start |

The POC verifies **HS256** with `AUTH_JWT_SECRET` so it runs fully offline. `field_ops_bff.devtoken`
mints local tokens for curl and the Android emulator.

---

## 5. Consequences

- **Positive:** Seven negative-path tests now back the security claims: missing, forged, expired and
  `alg=none` tokens, body tenant smuggling, field agent approving, self-approval, and cross-tenant
  read/approve.
- **Negative:** The Android client must now hold a short-lived access token (obtained via the
  enterprise IdP) and send it as `Authorization: Bearer`.
- **Production path:**
  1. Replace HS256 with RS256/ES256 verified against the IdP JWKS (`PyJWKClient`, cached, `kid`-aware).
  2. Map IdP groups to `field_agent` / `supervisor` in the IdP, not in the BFF.
  3. Add per-tenant and per-subject rate limits (LLM06:2026) at the same dependency layer.
  4. Approval amounts above a second threshold require two distinct supervisors (four-eyes).
