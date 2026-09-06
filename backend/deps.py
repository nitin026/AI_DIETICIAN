"""
backend/deps.py
Request-scoped identity for the API.

Replaces the old `user_id: str = "demo-user"` defaults. Every request now has to
say who it is for, either in the JSON body (`user_id`) or — for multipart/form
uploads and GET endpoints, where a body field is awkward — via the `X-User-Id`
header the frontend attaches to every call (see frontend/src/api.js).

This is *identity*, not *authentication*: the client asserts its id and the
server trusts it. That is fine for an anonymous prototype and it fixes the real
bug (concurrent users clobbering each other's rows). When you add real accounts,
swap the body of `current_user_id` for a signed-cookie/JWT lookup — no router
signature changes.
"""
from __future__ import annotations

import re

from fastapi import Header, HTTPException, Query

# Broad enough for UUID4, and for opaque ids you might issue later.
USER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:@-]{6,64}$")

# Ids that used to be the shared default. Rejecting them stops old clients from
# silently writing into one global bucket again.
BLOCKED_USER_IDS = {"demo-user", "demo_user", "default", "anonymous", "null", "undefined"}

# Bucket for rows persisted before user_id became mandatory. Deliberately not a
# valid inbound id: nothing new can ever be written here, so orphans stay visible
# instead of blending into a live user's data.
UNASSIGNED_USER_ID = "unassigned"


def validate_user_id(value: str) -> str:
    """Normalise and validate a client-supplied user id. Raises ValueError."""
    candidate = (value or "").strip()
    if not candidate:
        raise ValueError("user_id is required")
    if candidate.lower() in BLOCKED_USER_IDS:
        raise ValueError(
            "user_id 'demo-user' is no longer accepted — the client must send a "
            "per-browser id (see frontend/src/session.js)"
        )
    if not USER_ID_PATTERN.match(candidate):
        raise ValueError(
            "user_id must be 6-64 characters of letters, digits, or _ . : @ -"
        )
    return candidate


async def current_user_id(
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    user_id: str | None = Query(default=None),
) -> str:
    """
    FastAPI dependency: resolve the caller's user id for endpoints that have no
    JSON body to carry it (file uploads, GET reads).

        @router.get("/summary")
        async def summary(user_id: str = Depends(current_user_id)): ...
    """
    raw = x_user_id or user_id
    try:
        return validate_user_id(raw or "")
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


async def optional_user_id(
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    user_id: str | None = Query(default=None),
) -> str | None:
    """Same as `current_user_id` but returns None instead of raising."""
    try:
        return validate_user_id((x_user_id or user_id) or "")
    except ValueError:
        return None
