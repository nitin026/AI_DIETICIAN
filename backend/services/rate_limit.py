"""
services/rate_limit.py

A sliding-window request limiter for routes that cost money or write data
without a login: demo activation today, the LLM and upload routes later.

The bucket store is bounded (least-recently-used keys are evicted), so a client
that rotates keys cannot grow it without limit. Like login_throttle, the state
lives in this process: correct for one instance, and SECURITY.md says it must
move to Redis or the proxy before scaling out.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict, deque


class SlidingWindowLimiter:
    def __init__(self, max_events: int, window_seconds: float, max_keys: int = 10_000) -> None:
        self._max_events = max_events
        self._window = window_seconds
        self._max_keys = max_keys
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def hit(self, key: str, now: float | None = None) -> float:
        """
        Record one event for `key`.

        Returns 0 when allowed, otherwise the seconds until the oldest event in
        the window expires (suitable for a Retry-After header). A refused event
        is not recorded, so a client that waits is not penalised further.
        """
        now = time.monotonic() if now is None else now
        with self._lock:
            bucket = self._buckets.pop(key, None) or deque()
            while bucket and now - bucket[0] >= self._window:
                bucket.popleft()
            if len(bucket) >= self._max_events:
                self._buckets[key] = bucket
                return max(0.0, self._window - (now - bucket[0]))
            bucket.append(now)
            self._buckets[key] = bucket
            while len(self._buckets) > self._max_keys:
                self._buckets.popitem(last=False)
            return 0.0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


def client_key(request) -> str:
    """Client address for limiting; X-Forwarded-For only behind a trusted proxy."""
    from backend.config import get_settings

    if get_settings().trust_proxy_headers:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# ── Per-action limits for expensive routes ─────────────────────────────────
# Each LLM call, OCR and transcription is paid per request, and nothing
# stopped one account (or a script holding its token) from looping a route.
# Generous for a person, tight for a script. (events, window seconds)
ACTION_LIMITS: dict[str, tuple[int, float]] = {
    # Per client address, so loose: Indian mobile carriers put many people
    # behind one address (CGNAT).
    "signup": (60, 60 * 60),
    "chat": (40, 10 * 60),
    "meal_plan": (12, 60 * 60),
    "report_upload": (20, 60 * 60),
    "image_upload": (40, 60 * 60),
    "voice": (60, 60 * 60),
    "otp": (5, 60 * 60),
}
_action_limiters = {name: SlidingWindowLimiter(n, window) for name, (n, window) in ACTION_LIMITS.items()}


def enforce(action: str, key: str) -> None:
    """Raise 429 with Retry-After when `key` has used up `action`'s budget."""
    from fastapi import HTTPException

    from backend.config import get_settings

    if not get_settings().rate_limits_enabled:
        return
    wait = _action_limiters[action].hit(key)
    if wait:
        seconds = int(wait) + 1
        when = f"{seconds} seconds" if seconds < 90 else f"{round(seconds / 60)} minutes"
        raise HTTPException(status_code=429, detail=f"Too many requests. Please try again in {when}.",
                            headers={"Retry-After": str(seconds)})


def limit(action: str):
    """Dependency: limit `action` per signed-in account."""
    from fastapi import Depends

    from backend.deps import current_user_id

    async def dependency(user_id: str = Depends(current_user_id)) -> str:
        enforce(action, f"user:{user_id}")
        return user_id

    return Depends(dependency)


def reset_action_limits() -> None:
    for limiter in _action_limiters.values():
        limiter.reset()
