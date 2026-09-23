"""
services/token_service.py
=========================

Token revocation, so that logging out actually logs you out.

`POST /api/auth/logout` used to return `{"message": "Logged out successfully."}`
and nothing else. The 14-day token it was issued with stayed valid for the rest
of its life: a user who logged out on a shared machine, or an administrator
responding to a leaked token, had no way to withdraw it. The endpoint reported
an outcome it did not produce.

Every token now carries a `jti`. Logging out records that `jti` here, and every
authenticated request checks it. The table is the revocation list; rows expire
with the tokens they refer to, so it does not grow without bound.

WHAT THIS IS NOT. It is a denylist, which means it is only as available as the
database. That is the standard trade-off for stateless tokens, and the
alternative — short access tokens plus a refresh flow — is a larger change than
this one. Access-token lifetime is also now a day rather than a fortnight, so
the window a missed revocation leaves open is correspondingly smaller.
"""
from __future__ import annotations

from datetime import datetime, timezone

from loguru import logger
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.models.db_models import RevokedToken


def revoke(db: Session, jti: str, user_id: str, expires_at: datetime) -> None:
    """Record a token as no longer usable. Revoking twice is not an error."""
    if not jti:
        # A token minted before `jti` existed cannot be revoked individually.
        logger.warning("Logout for user {} could not revoke a token with no jti", user_id)
        return
    if db.get(RevokedToken, jti) is not None:
        return
    db.add(RevokedToken(
        jti=jti,
        user_id=user_id,
        expires_at=expires_at,
        revoked_at=datetime.now(timezone.utc),
    ))
    db.commit()


def is_revoked(db: Session, jti: str | None) -> bool:
    if not jti:
        return False
    return db.get(RevokedToken, jti) is not None


def revoke_all_for_user(db: Session, user_id: str, jtis: list[tuple[str, datetime]]) -> int:
    """Revoke a set of known tokens for one user, e.g. on a password change."""
    count = 0
    for jti, expires_at in jtis:
        revoke(db, jti, user_id, expires_at)
        count += 1
    return count


def purge_expired(db: Session) -> int:
    """
    Drop revocation rows for tokens that have expired anyway.

    A revoked token that is also expired is refused by signature validation, so
    keeping the row buys nothing. Without this the table only ever grows.
    """
    now = datetime.now(timezone.utc)
    stale = db.execute(
        select(RevokedToken.jti).where(RevokedToken.expires_at < now)
    ).scalars().all()
    if not stale:
        return 0
    db.execute(delete(RevokedToken).where(RevokedToken.jti.in_(stale)))
    db.commit()
    logger.info("Purged {} expired token revocations", len(stale))
    return len(stale)
