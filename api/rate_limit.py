"""Limits on starting reviews.

The showcase has no sign-in and every review makes six OpenAI calls, so
starting a review is the one thing worth limiting. Other requests (the page,
polling, reports) are cheap and are not limited.

Limits, all overridable through environment variables:
  REVIEWS_PER_IP_PER_HOUR  reviews one client may start in any 60 minutes (3)
  REVIEWS_PER_DAY          reviews all clients together may start in any 24 hours (20)
  MAX_CONCURRENT_REVIEWS   reviews running at the same time (1)

Counts live in memory, so they reset when the server restarts; that is fine
for a single small instance. Behind a reverse proxy, uvicorn's proxy headers
support (on by default for 127.0.0.1) supplies the real client address.
"""

import math
import os
import threading
import time
from collections import deque
from typing import Deque, Dict

from fastapi import HTTPException, Request

HOUR = 3600
DAY = 24 * HOUR


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, default))
    except ValueError:
        return default
    return max(value, 1)


class ReviewLimiter:

    def __init__(self, per_ip_per_hour: int, per_day: int, max_concurrent: int):
        self.per_ip_per_hour = per_ip_per_hour
        self.per_day = per_day
        self.max_concurrent = max_concurrent
        self._lock = threading.Lock()
        self._by_ip: Dict[str, Deque[float]] = {}
        self._all: Deque[float] = deque()
        self._running = 0

    def _prune(self, now: float) -> None:
        while self._all and now - self._all[0] >= DAY:
            self._all.popleft()
        for ip in list(self._by_ip):
            stamps = self._by_ip[ip]
            while stamps and now - stamps[0] >= HOUR:
                stamps.popleft()
            if not stamps:
                del self._by_ip[ip]

    @staticmethod
    def _reject(message: str, retry_after: float) -> HTTPException:
        return HTTPException(
            status_code=429,
            detail=message,
            headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
        )

    def acquire(self, ip: str) -> None:
        """Reserve one review for this client, or raise 429. Pair with release()."""
        now = time.time()

        with self._lock:
            self._prune(now)

            if self._running >= self.max_concurrent:
                raise self._reject(
                    "Another review is running right now. Please try again in a minute.",
                    30,
                )

            stamps = self._by_ip.get(ip, deque())
            if len(stamps) >= self.per_ip_per_hour:
                wait = HOUR - (now - stamps[0])
                raise self._reject(
                    f"You can start {self.per_ip_per_hour} reviews per hour. "
                    f"Please try again in {math.ceil(wait / 60)} min.",
                    wait,
                )

            if len(self._all) >= self.per_day:
                wait = DAY - (now - self._all[0])
                raise self._reject(
                    "This demo has reached its daily review limit. "
                    f"Please try again in {math.ceil(wait / HOUR)} h.",
                    wait,
                )

            stamps.append(now)
            self._by_ip[ip] = stamps
            self._all.append(now)
            self._running += 1

    def release(self) -> None:
        with self._lock:
            self._running = max(0, self._running - 1)

    def describe(self) -> Dict[str, int]:
        return {
            "per_ip_per_hour": self.per_ip_per_hour,
            "per_day": self.per_day,
            "max_concurrent": self.max_concurrent,
        }


limiter = ReviewLimiter(
    per_ip_per_hour=_env_int("REVIEWS_PER_IP_PER_HOUR", 3),
    per_day=_env_int("REVIEWS_PER_DAY", 20),
    max_concurrent=_env_int("MAX_CONCURRENT_REVIEWS", 1),
)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"
