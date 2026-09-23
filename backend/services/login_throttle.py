"""
services/login_throttle.py
==========================

Rate limiting for password attempts.

`POST /api/auth/login` had none. An attacker could try passwords against a known
email address as fast as the server would answer — which, with bcrypt at the
default cost, is still thousands of attempts an hour, and the accounts here hold
diagnoses and medication lists.

Two counters, because they fail in different ways:

* **per account** — stops one address being ground down, whatever the source;
* **per client address** — stops one source spraying one password across many
  addresses, which the per-account counter never sees.

WHAT THIS IS NOT. The state is in this process's memory, so it resets on restart
and is not shared between instances. For a single-instance deployment that is
the honest amount of machinery; behind more than one, this needs to move to
Redis or to the proxy, and SECURITY.md says so rather than leaving the reader to
assume it scales.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

#: Failures tolerated before an account is locked out.
MAX_ACCOUNT_FAILURES = 5
#: Failures tolerated from one client address, across all accounts.
MAX_ADDRESS_FAILURES = 20
#: How long failures are remembered.
WINDOW_SECONDS = 15 * 60
#: How long a lockout lasts once tripped.
LOCKOUT_SECONDS = 15 * 60


@dataclass
class _Bucket:
    failures: list[float] = field(default_factory=list)
    locked_until: float = 0.0


class LoginThrottle:
    def __init__(
        self,
        max_account_failures: int = MAX_ACCOUNT_FAILURES,
        max_address_failures: int = MAX_ADDRESS_FAILURES,
        window_seconds: float = WINDOW_SECONDS,
        lockout_seconds: float = LOCKOUT_SECONDS,
    ) -> None:
        self._max_account = max_account_failures
        self._max_address = max_address_failures
        self._window = window_seconds
        self._lockout = lockout_seconds
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    # -- internals ---------------------------------------------------------

    def _prune(self, bucket: _Bucket, now: float) -> None:
        cutoff = now - self._window
        bucket.failures = [at for at in bucket.failures if at > cutoff]

    def _retry_after(self, key: str, now: float) -> float:
        bucket = self._buckets.get(key)
        if bucket is None:
            return 0.0
        return max(0.0, bucket.locked_until - now)

    # -- public ------------------------------------------------------------

    def retry_after(self, email: str, client_ip: str | None) -> int:
        """
        Seconds the caller must wait, or 0 if they may try now.

        Checked *before* the password is verified, so a locked-out caller never
        reaches bcrypt — otherwise the lockout still costs a hash per attempt.
        """
        now = time.monotonic()
        with self._lock:
            waits = [self._retry_after(f"email:{email.lower()}", now)]
            if client_ip:
                waits.append(self._retry_after(f"ip:{client_ip}", now))
            return int(max(waits)) + 1 if max(waits) > 0 else 0

    def record_failure(self, email: str, client_ip: str | None) -> None:
        now = time.monotonic()
        with self._lock:
            for key, limit in (
                (f"email:{email.lower()}", self._max_account),
                (f"ip:{client_ip}", self._max_address) if client_ip else (None, 0),
            ):
                if key is None:
                    continue
                bucket = self._buckets.setdefault(key, _Bucket())
                self._prune(bucket, now)
                bucket.failures.append(now)
                if len(bucket.failures) >= limit:
                    bucket.locked_until = now + self._lockout
                    bucket.failures.clear()

    def record_success(self, email: str, client_ip: str | None) -> None:
        """A correct password clears that account's counter, but not the address's.

        Clearing the address counter too would let an attacker who happens to
        own one valid account reset their spray budget at will.
        """
        with self._lock:
            self._buckets.pop(f"email:{email.lower()}", None)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


#: Process-wide instance used by the auth router.
login_throttle = LoginThrottle()
