"""In-memory sessions. Lost on restart, as designed."""

import threading
import time
import uuid
from dataclasses import dataclass, field


@dataclass
class Session:
    id: str
    dataset: object | None = None
    answers: dict = field(default_factory=dict)  # insertion ordered
    touched: float = field(default_factory=time.monotonic)
    lock: threading.RLock = field(default_factory=threading.RLock)


class Sessions:
    """Session registry with idle expiry and a capacity limit."""

    def __init__(self, capacity: int, idle_seconds: float, clock=time.monotonic) -> None:
        self.capacity, self.idle_seconds, self.clock = capacity, idle_seconds, clock
        self.items: dict[str, Session] = {}
        self.lock = threading.RLock()

    def get(self, cookie: str | None) -> Session:
        """Return the session for this cookie. Unknown IDs get a new session."""
        with self.lock:
            now = self.clock()
            for key in [k for k, s in self.items.items()
                        if now - s.touched > self.idle_seconds]:
                del self.items[key]
            session = self.items.get(cookie or "")
            if session is None:
                if len(self.items) >= self.capacity:
                    del self.items[min(self.items, key=lambda k: self.items[k].touched)]
                session = Session(uuid.uuid4().hex)  # never reuse a client-chosen ID
                self.items[session.id] = session
            session.touched = now
            return session
