"""[Enhancement] Tamper-evident audit log: each line is chained to the one before."""

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64


def _digest(record: dict) -> str:
    text = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


class AuditLogger:
    """Append-only JSONL for one process. Callers must redact values first."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def _last_hash(self) -> str:
        if not self.path.exists() or not self.path.stat().st_size:
            return GENESIS
        with self.path.open(encoding="utf-8") as handle:
            for line in handle:
                pass
        return json.loads(line)["hash"]

    def write(self, **fields: object) -> str:
        """Add one record and return its hash."""
        with self._lock:
            record = {
                **fields,
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "previous_hash": self._last_hash(),
            }
            record["hash"] = _digest(record)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, default=str) + "\n")
            return record["hash"]

    def verify(self) -> int | None:
        """Return the first broken line number, or None if the chain is intact.

        Removing lines from the end is not detected unless the last hash is
        stored somewhere else.
        """
        previous = GENESIS
        with self.path.open(encoding="utf-8") as handle:
            for number, line in enumerate(handle, start=1):
                try:
                    record = json.loads(line)
                    claimed = record.pop("hash")
                except (ValueError, KeyError):
                    return number
                if record.get("previous_hash") != previous or _digest(record) != claimed:
                    return number
                previous = claimed
        return None
