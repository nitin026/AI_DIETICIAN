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

PROGRESSIVE, NOT A HARD LOCKOUT. Five wrong passwords used to lock the account
for 15 minutes, which let anyone who knew a patient's email keep them out of
their own account indefinitely with five requests every quarter hour. Now the
wait starts at 30 seconds and doubles with each further failure, up to 15
minutes: a guesser still gets only a handful of tries an hour, while the
owner, who typically mistypes once or twice, is barely slowed (OWASP
Authentication Cheat Sheet, "Account lockout"). The store is LRU-bounded so
rotating addresses or emails cannot grow it without limit.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field

#: Failures tolerated (no delay) before an account is slowed.
MAX_ACCOUNT_FAILURES = 5
#: Failures tolerated from one client address, across all accounts.
MAX_ADDRESS_FAILURES = 20
#: How long failures are remembered; longer than the longest delay, so the
#: delay keeps growing for a persistent guesser.
WINDOW_SECONDS = 60 * 60
#: The first delay once the free failures are used up; it doubles each time.
BASE_DELAY_SECONDS = 30
#: The longest single delay.
LOCKOUT_SECONDS = 15 * 60
#: Most keys held at once (least recently used are dropped).
MAX_KEYS = 50_000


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
        base_delay_seconds: float = BASE_DELAY_SECONDS,
        max_keys: int = MAX_KEYS,
    ) -> None:
        self._max_account = max_account_failures
        self._max_address = max_address_failures
        self._window = window_seconds
        self._max_delay = lockout_seconds
        self._base_delay = base_delay_seconds
        self._max_keys = max_keys
        self._buckets: OrderedDict[str, _Bucket] = OrderedDict()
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

    def delay_for(self, failures: int, limit: int) -> float:
        """Seconds to wait after `failures` failures with `limit` free ones."""
        if failures < limit:
            return 0.0
        return float(min(self._base_delay * 2 ** (failures - limit), self._max_delay))

    # -- public ------------------------------------------------------------

    def retry_after(self, email: str, client_ip: str | None) -> int:
        """
        Seconds the caller must wait, or 0 if they may try now.

        Checked *before* the password is verified, so a delayed caller never
        reaches bcrypt -- otherwise the delay still costs a hash per attempt.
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
            keys = [(f"email:{email.lower()}", self._max_account)]
            if client_ip:
                keys.append((f"ip:{client_ip}", self._max_address))
            for key, limit in keys:
                bucket = self._buckets.pop(key, None) or _Bucket()
                self._prune(bucket, now)
                bucket.failures.append(now)
                delay = self.delay_for(len(bucket.failures), limit)
                if delay:
                    bucket.locked_until = now + delay
                self._buckets[key] = bucket  # most recently used at the end
            while len(self._buckets) > self._max_keys:
                self._buckets.popitem(last=False)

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
