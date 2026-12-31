"""HTTP endpoints under /api."""

import csv
import io
import json
import math
from typing import Literal

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from app.engine.findings import NARRATOR_SYSTEM, fact_check
from app.engine.models import Plan
from app.engine.planner import PLANNER_SYSTEM, defaults
from app.engine.graph import ask_graph
from app.export.brief import ReviewError, make_brief
from app.finops.estimator import cost, count_tokens, load_prices
from app.guardrails import pii
from app.guardrails.policy import inspect
from app.ingest.label_graph import review_labels_graph
from app.ingest.labels import LABEL_SYSTEM, LabelReview
from app.ingest.loader import ingest
from app.llm.gateway import messages_for
from app.llm.router import route
from app.observability.tracing import traced
from app.profile.service import schema_context

VERSION = "1.0.0"
PREVIEW_ROWS = 8
DISCLOSURE = (
    "AI may help plan and word answers. Table and column names, aggregate statistics, "
    "redacted questions, computed findings and screened category labels may be sent "
    "to the model. Raw rows and files are not."
)

router = APIRouter(prefix="/api")


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2000)


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer_ids: list[str] = Field(min_length=1, max_length=5)
    reviewer: str = Field(min_length=2, max_length=80)
    sql_reviewed: bool
    caveats_read: bool
    format: Literal["pdf", "markdown"]


def clean(value):
    """Make a value safe for JSON: no NumPy types, NaN or infinity."""
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _context(request: Request):
    return request.app.state.runtime, request.state.session


def _require_dataset(session):
    if session.dataset is None:
        raise HTTPException(400, "Load a dataset first")
    return session.dataset


def _suggestions(dataset) -> list[str]:
    d = defaults(dataset.health)
    measure, dimension, date = d["measure"], d["dimension"], d["date"]
    out = []
    if measure and dimension:
        out += [f"Total {measure} by {dimension}", f"Average {measure} by {dimension}"]
    if measure and date:
        out.append(f"Monthly {measure} trend")
    return out or ["How many rows?"]


def _describe(dataset) -> dict:
    return clean({
        "name": dataset.name,
        "fingerprint": dataset.fingerprint[:12],
        "tables": dataset.health,
        "rows": sum(p["rows"] for p in dataset.health.values()),
        "source_rows": sum(p["source_rows"] for p in dataset.health.values()),
        "preview": {
            name: frame.head(PREVIEW_ROWS).astype(object).to_dict("records")
            for name, frame in dataset.tables.items()
        },
        "suggestions": _suggestions(dataset),
    })


def _load(runtime, session, content: bytes, filename: str) -> dict:
    """Ingest and review. The old dataset is replaced only on success."""
    try:
        dataset = ingest(content, filename, runtime.settings)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    call = runtime.gateway.bind(session.id, dataset.fingerprint)
    model = route("label_review", runtime.settings)

    def reviewer(payload: dict) -> LabelReview:
        body = {**payload, "response_schema": LabelReview.model_json_schema()}
        return LabelReview.model_validate(call(model, LABEL_SYSTEM, body))

    with traced(runtime.tracer, runtime.settings.langsmith_project):
        review_labels_graph(dataset, reviewer, model)
    session.dataset = dataset
    session.answers.clear()
    runtime.ledger.record_audit(
        session=session.id, rule="ingestion", action="allowed", text=dataset.name)
    return _describe(dataset)


@router.get("/health")
def health(request: Request) -> dict:
    runtime, session = _context(request)
    return {
        "version": VERSION,
        "ai_configured": True,
        "ai_connected": bool(runtime.gateway.cache),
        "pii_engine": pii.engine_mode(),
        "budget": runtime.settings.finops_session_budget_usd,
        "spent": runtime.ledger.spent(session.id),
        "disclosure": DISCLOSURE,
    }


@router.post("/demo")
def demo(request: Request) -> dict:
    runtime, session = _context(request)
    path = runtime.root / "fixtures" / "saas_subscriptions.csv"
    if not path.exists():
        raise HTTPException(503, "The demo data is not available")
    with session.lock:
        return _load(runtime, session, path.read_bytes(), path.name)


@router.post("/upload")
def upload(request: Request, file: UploadFile = File(...)) -> dict:
    runtime, session = _context(request)
    content = file.file.read(runtime.settings.max_upload_bytes + 1)
    with session.lock:
        return _load(runtime, session, content, file.filename or "upload.csv")


@router.get("/dataset")
def dataset_description(request: Request) -> dict:
    _, session = _context(request)
    return _describe(_require_dataset(session))


@router.post("/ask")
def ask_question(request: Request, body: Question) -> dict:
    runtime, session = _context(request)
    with session.lock:
        dataset = _require_dataset(session)
        before = len(runtime.ledger.usage_rows(session.id))
        with traced(runtime.tracer, runtime.settings.langsmith_project):
            answer = ask_graph(
                dataset, body.question, runtime.settings,
                runtime.gateway.bind(session.id, dataset.fingerprint),
                pii.redact, runtime.ledger, session.id)
        used = runtime.ledger.usage_rows(session.id)[before:]
        answer["cost"] = sum(r["actual"] for r in used)
        answer["tokens"] = sum(r["input_tokens"] + r["output_tokens"] for r in used)
        answer = clean(answer)
        runtime.audit.write(
            trace_id=answer["id"], session=session.id, question=answer["question"],
            status=answer["status"], sql=(answer.get("plan") or {}).get("sql"),
            tokens=answer["tokens"], cost=answer["cost"])
        if answer["status"] == "success":
            session.answers[answer["id"]] = answer
            while len(session.answers) > runtime.settings.max_answers_per_session:
                del session.answers[next(iter(session.answers))]
    return answer


@router.get("/answers")
def answers(request: Request) -> list:
    _, session = _context(request)
    return list(session.answers.values())


@router.get("/audit")
def audit(request: Request) -> list:
    runtime, session = _context(request)
    return [
        {"timestamp": t, "rule": rule, "action": action, "input": text}
        for t, rule, action, text in runtime.ledger.recent_audit(session.id)
    ]


@router.get("/finops")
def finops(request: Request) -> dict:
    runtime, session = _context(request)
    settings = runtime.settings
    report = runtime.ledger.summary(
        session.id, settings.finops_session_budget_usd, settings.finops_warn_at_pct,
        len(session.answers))
    return {
        **report,
        "budget": settings.finops_session_budget_usd,
        "ledger": runtime.ledger.usage_rows(session.id),
        "prices": load_prices(),
        "label": "Estimates from a dated price list, not an invoice",
    }


@router.get("/finops/export")
def finops_export(request: Request) -> Response:
    runtime, session = _context(request)
    buffer = io.StringIO()
    fields = ["timestamp", "task", "model", "input_tokens", "output_tokens",
              "estimate", "actual", "status", "latency_ms"]
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    writer.writerows(runtime.ledger.usage_rows(session.id))
    return Response(buffer.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="dataveda-ai-usage.csv"'})


@router.post("/estimate")
def estimate(request: Request, body: Question) -> dict:
    runtime, session = _context(request)
    dataset = _require_dataset(session)
    safe = pii.redact(body.question.strip())
    if inspect(safe):
        raise HTTPException(400, "This request is not allowed")
    payload = {"question": safe, "schema": schema_context(dataset.health),
               "response_schema": Plan.model_json_schema()}
    tokens, approximate = count_tokens(messages_for(PLANNER_SYSTEM, payload))
    limit = runtime.settings.llm_max_output_tokens
    models = (runtime.settings.llm_model_simple, runtime.settings.llm_model_complex)
    return {
        "input_tokens": tokens, "approximate": approximate,
        "estimates": [{"model": m, "upper_bound": cost(m, tokens, limit)} for m in models],
    }


@router.get("/metrics")
def metrics(request: Request) -> dict:
    runtime, session = _context(request)
    path = runtime.root / "docs" / "eval_results.json"
    return {
        "evaluation": json.loads(path.read_text()) if path.exists() else None,
        "answers": len(session.answers),
        "audit_events": len(runtime.ledger.recent_audit(session.id)),
    }


@router.get("/transparency")
def transparency(request: Request) -> dict:
    runtime, _ = _context(request)
    s = runtime.settings
    return {
        "routes": {
            "templates_and_safety": "no model",
            "label_review_classification_narration": s.llm_model_simple,
            "planning": "simple or complex, by rules",
            "repair_and_export_summary": s.llm_model_complex,
        },
        "disclosure": DISCLOSURE,
        "sent": ["schema names and types", "aggregate statistics", "redacted question",
                 "computed findings", "screened category labels with counts"],
        "never_sent": ["raw rows", "source files", "previews", "file paths", "credentials"],
        "limits": {"upload_bytes": s.max_upload_bytes, "result_rows": s.max_result_rows,
                   "sql_timeout_s": s.sql_timeout_s,
                   "session_budget_usd": s.finops_session_budget_usd},
        "pii_engine": pii.engine_mode(),
    }


def _summary(runtime, session, selected: list[dict]) -> tuple[str, str]:
    """AI synthesis from findings, falling back to the computed text."""
    facts = [fact for answer in selected for fact in answer["findings"]]
    fallback = (" ".join(facts), "computed")

    def valid(data: dict) -> None:
        if not isinstance(data.get("narrative"), str):
            raise ValueError("narrative is missing")

    try:
        text = runtime.gateway.call(
            task="export_synthesis", model=route("export_synthesis", runtime.settings),
            system=NARRATOR_SYSTEM, payload={"facts": facts}, validator=valid,
            session=session.id, fingerprint=session.dataset.fingerprint)["narrative"]
    except Exception:  # the summary is optional
        return fallback
    return (text, "model") if text and fact_check(text, facts) else fallback


@router.post("/export")
def export(request: Request, body: ExportRequest) -> Response:
    runtime, session = _context(request)
    with session.lock:
        dataset = _require_dataset(session)
        if not (body.sql_reviewed and body.caveats_read and body.reviewer.strip()):
            raise HTTPException(400, "Both review confirmations and a name are required")
        missing = [i for i in body.answer_ids if i not in session.answers]
        if missing:
            raise HTTPException(404, "An answer was not found in this session")
        selected = [session.answers[i] for i in body.answer_ids]
        with traced(runtime.tracer, runtime.settings.langsmith_project):
            summary = _summary(runtime, session, selected)
        try:
            document = make_brief(
                dataset, selected, body.reviewer, body.sql_reviewed, body.caveats_read,
                body.format, pii.redact, summary)
        except ReviewError as error:
            raise HTTPException(400, str(error)) from error
        runtime.ledger.record_audit(
            session=session.id, rule="export", action="allowed",
            text=pii.redact(body.reviewer))
    extension, media = (("pdf", "application/pdf") if body.format == "pdf"
                        else ("md", "text/markdown"))
    return Response(document, media_type=media, headers={
        "Content-Disposition":
            f'attachment; filename="dataveda-executive-brief.{extension}"'})