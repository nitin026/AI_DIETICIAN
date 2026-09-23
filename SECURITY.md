# Security model

The absence of a written access model is how this application ended up with 36 of
55 routes serving and accepting clinical data without authentication. This file
is the model. Change it in the same commit that changes the behaviour.

## Authentication

**A signed JWT is the only credential.** It is supplied as
`Authorization: Bearer <token>` or `X-Auth-Token`, issued by `/api/auth/login`
and `/api/auth/signup`, and verified in `backend/deps.py`.

Two dependencies resolve the caller:

| Dependency | Returns | Use when |
|---|---|---|
| `current_user_id` | the `sub` claim | you only need the id (no DB round-trip) |
| `get_current_user` | the `User` row | you need the account record or its role |

Anything else a client can type is **not** a credential. In particular
`X-User-Id` and `?user_id=` used to be accepted as fallbacks; they are not, and
must not be reintroduced. `validate_user_id` still exists, but it validates the
*shape* of an id carried in a request body — it proves nothing about identity.

## Authorization

Authentication is not authorization. A route that names a `user_id` in its path
or body must pass it through `assert_can_access(requested, authenticated)`, which
returns the id to operate on and raises **403** on a mismatch.

```python
router = APIRouter(dependencies=[Depends(current_user_id)])

@router.get("/{user_id}")
async def read(user_id: str, auth_id: str = Depends(current_user_id)) -> dict:
    owner = assert_can_access(user_id, auth_id)
    ...
```

When a request body carries `user_id`, overwrite it with the authorized value
before persisting. Never write the client's copy.

## Roles

`User.role` is `"patient"` (default) or one of `deps.CLINICIAN_ROLES`
(`clinician`, `admin`). Routes that read **across** patients are gated by
`require_clinician`:

- `/api/clinic/*` — patient roster and per-patient dashboards
- `/api/observability/*` — all-user messaging and adherence roll-up

Promotion is a deliberate `UPDATE`; no migration or signup path grants a
clinician role.

## Public routes

Only these may be reached without a token:

```
/health  /api  /docs  /docs/oauth2-redirect  /redoc  /openapi.json
/api/auth/signup  /api/auth/login
/api/demo/personas  /api/demo/activate
```

`/api/demo/activate` seeds fictional accounts and mints tokens for them. It may
only ever mint a token for a persona's own fixed demo id — it previously accepted
a caller-supplied `user_id` and passed it straight to `create_access_token`,
which made it an unauthenticated account-takeover primitive. Set
`ENABLE_DEMO_PERSONAS=false` anywhere real accounts exist.

`tests/test_authorization.py::test_every_user_scoped_route_requires_a_token`
enumerates `app.routes` and asserts everything outside that list returns 401
without a token. Adding a route to the allowlist should be a reviewed decision.

## CORS

`CORS_ALLOW_ORIGINS` is a comma-separated allowlist, defaulting to the local dev
origin. It was `["*"]`, which with credentials in play let any site drive this
API using a logged-in user's browser. Set it to your deployed frontend origin.

## Sessions

- **Logout revokes.** Every token carries a `jti`; `POST /api/auth/logout` writes
  it to the `revoked_tokens` table and both `get_current_user` and
  `current_user_id` check that table, so a logged-out token reaches no endpoint.
  Only the token the request was made with is revoked — other devices stay
  signed in. Rows are purged once the token they name has expired anyway.
- **Access tokens last a day**, not a fortnight. Revocation is a denylist and is
  only as available as the database, so the token's own lifetime is the backstop
  on how long a token nobody managed to revoke stays usable.
- **The browser authenticates with an `HttpOnly` cookie**
  (`ai_dietitian_session`, `SameSite=Strict`, `Secure` when `COOKIE_SECURE=1`).
  The frontend no longer writes the token to `localStorage`; it keeps it in
  memory for the life of the page and lets the cookie carry the session across
  reloads. `SameSite=Strict` is what makes cookie auth safe here without a CSRF
  token — the frontend is served by this same application, so no legitimate
  cross-site request needs the cookie.
- **Login is rate limited**, per account and per client address, in
  `services/login_throttle.py`. The check runs before the password is verified,
  so a locked-out caller does not still cost a bcrypt hash per attempt.

## Known gaps

These are tracked but **not** fixed. Do not read this file as a clean bill of health.

- **The login throttle is in-process.** It resets on restart and is not shared
  between instances. Behind more than one worker this needs to move to Redis or
  to the proxy.
- **Revocation depends on the database.** If it is unreachable, the request
  fails closed (401) — but a denylist is still weaker than short access tokens
  plus a refresh flow, which is the real fix.
- **An XSS can still use the session while the page is open.** It cannot read
  the cookie or steal a token that outlives the page, but it can make requests
  as the user. Content Security Policy is the missing control.
- **No audit log.** Clinician reads of patient records are not recorded.
