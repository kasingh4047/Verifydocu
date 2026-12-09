"""Sliding-window rate limiters.

``DatabaseRateLimiter`` (used by the application) stores hits in the shared database,
so limits hold across API processes and restarts. Keys are hashed, so client
addresses and usernames are not stored in clear. ``RateLimiter`` is an in-process
variant kept for single-process tools and tests.
"""

import hashlib
import random
import threading
import time
from collections import defaultdict, deque
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session


class RateLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def blocked(self, key: str) -> bool:
        """True when the key has reached the limit, without recording a new hit."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            return len(hits) >= self.limit

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True



class DatabaseRateLimiter:
    def __init__(self, engine, name: str, limit: int, window_seconds: int):
        self.engine, self.name, self.limit, self.window = engine, name, limit, window_seconds

    def _key(self, key: str) -> str:
        return hashlib.sha256(f"{self.name}:{key}".encode()).hexdigest()

    def _count(self, db: Session, key: str, now) -> int:
        from app.models import RateLimitEvent
        return db.scalar(select(func.count()).where(RateLimitEvent.key == key, RateLimitEvent.created_at > now - timedelta(seconds=self.window)))

    def blocked(self, key: str) -> bool:
        from app.models.kyc import utcnow
        with Session(self.engine) as db:
            return self._count(db, self._key(key), utcnow()) >= self.limit

    def allow(self, key: str) -> bool:
        from app.models import RateLimitEvent
        from app.models.kyc import utcnow
        hashed, now = self._key(key), utcnow()
        with Session(self.engine) as db:
            if self._count(db, hashed, now) >= self.limit:
                return False
            db.add(RateLimitEvent(key=hashed, created_at=now))
            if random.random() < 0.02:  # occasional cleanup of expired hits
                db.execute(delete(RateLimitEvent).where(RateLimitEvent.created_at < now - timedelta(days=1)))
            db.commit()
            return True
