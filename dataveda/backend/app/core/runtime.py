"""Shared services, built once per application (no hidden globals)."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.core.state import Sessions
from app.finops.ledger import Ledger
from app.guardrails import pii
from app.guardrails.audit_logger import AuditLogger
from app.llm.gateway import Gateway
from app.llm.langchain_transport import langchain_transport
from app.observability.tracing import build_client


@dataclass
class Runtime:
    settings: Settings
    sessions: Sessions
    ledger: Ledger
    gateway: Gateway
    audit: AuditLogger
    root: Path
    tracer: object | None = None  # filtered LangSmith client


def build_runtime(
    settings: Settings | None = None, data_dir: Path | None = None,
    transport: Callable | None = None, tracer: object | None = None,
) -> Runtime:
    settings = settings or get_settings()
    data_dir = data_dir or PROJECT_ROOT / "data"
    ledger = Ledger(data_dir / "finops.db")
    gateway = Gateway(settings, ledger, transport or langchain_transport(settings), pii.redact)
    key = settings.langsmith_api_key.get_secret_value()
    if tracer is None and settings.langsmith_tracing and key:
        tracer = build_client(key, settings.langsmith_api_url, pii.redact)
    return Runtime(
        settings=settings,
        sessions=Sessions(settings.max_sessions, settings.session_idle_hours * 3600),
        ledger=ledger, gateway=gateway,
        audit=AuditLogger(data_dir / "audit.jsonl"), root=PROJECT_ROOT, tracer=tracer,
    )
