"""Reviewed executive brief as Markdown or PDF, built in memory."""

import io
import json
from collections.abc import Callable
from xml.sax.saxutils import escape

MAX_ANSWERS = 5
MAX_CHART_GROUPS = 8
DISCLOSURE = (
    "AI may have assisted with planning and wording. Numbers were computed by code. "
    "The reviewer name is an entered attestation, not an authenticated approval."
)


class ReviewError(ValueError):
    """The review gate was not satisfied."""


def check_review(answers: list[dict], reviewer: str, sql_reviewed: bool,
                 caveats_read: bool) -> None:
    if not 1 <= len(answers) <= MAX_ANSWERS:
        raise ReviewError("Select one to five answers")
    if not 2 <= len(reviewer.strip()) <= 80:
        raise ReviewError("Enter a reviewer name of 2 to 80 characters")
    if sql_reviewed is not True or caveats_read is not True:
        raise ReviewError("Both review confirmations are required")
    if any(answer.get("status") != "success" for answer in answers):
        raise ReviewError("Only successful answers can be exported")


def chart_data(answer: dict) -> list[tuple[str, float]]:
    """Up to eight (label, value) pairs from the answer rows."""
    pairs = []
    for row in answer["rows"]:
        numbers = [v for v in row.values() if isinstance(v, (int, float)) and v == v]
        labels = [v for v in row.values() if isinstance(v, str)]
        if numbers and labels:
            pairs.append((labels[0], float(numbers[-1])))
    return pairs[:MAX_CHART_GROUPS]


def _sections(dataset, answers: list[dict], reviewer: str) -> list[tuple[str, list[str]]]:
    quality = [
        f"{name}: {p['rows']} analysis rows from {p['source_rows']}, "
        f"{p['completeness']}% complete, issues {json.dumps(p['issues'])}"
        for name, p in dataset.health.items()
    ]
    sections = [("Data coverage and quality", quality)]
    for answer in answers:
        plan = answer["plan"]
        evidence = plan.get("sql") or f"{plan.get('op') or plan['kind']}: {plan.get('params')}"
        sections.append((answer["title"], [
            f"Question: {answer['question']}",
            *answer["findings"],
            f"Evidence: {evidence}",
            f"Parameters: {plan.get('parameters', [])}",
            *[f"Caveat: {note}" for note in answer["caveats"]],
        ]))
    cost = sum(answer.get("cost", 0.0) for answer in answers)
    sections.append(("Attribution", [
        f"Reviewed by {reviewer}", f"Estimated AI cost: ${cost:.6f}", DISCLOSURE,
    ]))
    return sections


def _markdown(sections: list[tuple[str, list[str]]]) -> bytes:
    def safe(text: str) -> str:
        return " ".join(str(text).split()).replace("<", "&lt;").replace("|", "\\|")

    lines = ["# DataVeda executive brief"]
    for heading, items in sections:
        lines += ["", f"## {safe(heading)}", ""] + [f"- {safe(item)}" for item in items]
    return "\n".join(lines).encode("utf-8")


def _pdf(sections: list[tuple[str, list[str]]], answers: list[dict]) -> bytes:
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    story = [Paragraph("DataVeda executive brief", styles["Title"])]
    charts = {answer["title"]: chart_data(answer) for answer in answers}
    for heading, items in sections:
        story.append(Paragraph(escape(heading), styles["Heading2"]))
        story += [Paragraph(escape(str(item)), styles["BodyText"]) for item in items]
        pairs = charts.get(heading)
        if pairs:
            drawing, chart = Drawing(450, 180), VerticalBarChart()
            chart.x, chart.y, chart.width, chart.height = 50, 40, 380, 120
            chart.data = [[value for _, value in pairs]]
            chart.categoryAxis.categoryNames = [label[:14] for label, _ in pairs]
            chart.categoryAxis.labels.fontSize = 7
            chart.valueAxis.valueMin = min(0, *chart.data[0])
            drawing.add(chart)
            story += [drawing, Spacer(1, 8)]
    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, title="DataVeda executive brief").build(story)
    return buffer.getvalue()


def make_brief(dataset, answers: list[dict], reviewer: str, sql_reviewed: bool,
               caveats_read: bool, output: str, redactor: Callable[[str], str],
               summary: tuple[str, str] | None = None) -> bytes:
    """Check the review gate, then render 'markdown' or 'pdf'."""
    check_review(answers, reviewer, sql_reviewed, caveats_read)
    sections = _sections(dataset, answers, redactor(reviewer.strip()))
    if summary:
        text, source = summary
        sections.insert(0, (f"Executive summary ({source})", [text]))
    if output == "markdown":
        return _markdown(sections)
    if output == "pdf":
        return _pdf(sections, answers)
    raise ReviewError("The format must be pdf or markdown")