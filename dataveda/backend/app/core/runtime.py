"""Shared services, built once per application (no hidden globals)."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.core.state import Sessions
from app.finops.ledger import Ledger
from app.guardrails import pii
from app.guardrails.audit_logger import AuditLogger
from app.llm.gateway import Gateway, databricks_transport


@dataclass
class Runtime:
    settings: Settings
    sessions: Sessions
    ledger: Ledger
    gateway: Gateway
    audit: AuditLogger
    root: Path


def build_runtime(
    settings: Settings | None = None, data_dir: Path | None = None,
    transport: Callable | None = None,
) -> Runtime:
    settings = settings or get_settings()
    data_dir = data_dir or PROJECT_ROOT / "data"
    ledger = Ledger(data_dir / "finops.db")
    gateway = Gateway(settings, ledger, transport or databricks_transport(settings), pii.redact)
    return Runtime(
        settings=settings,
        sessions=Sessions(settings.max_sessions, settings.session_idle_hours * 3600),
        ledger=ledger, gateway=gateway,
        audit=AuditLogger(data_dir / "audit.jsonl"), root=PROJECT_ROOT,
    )
