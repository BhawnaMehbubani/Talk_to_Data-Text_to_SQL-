"""Typed plans. A model may only propose something that fits these shapes."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Operation = Literal[
    "distribution", "outliers_iqr", "correlation", "segment_share",
    "churn_rate_by", "trend_growth", "period_compare", "cohort_retention",
]


class OpParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table: str
    measure: str | None = None
    dimension: str | None = None
    date: str | None = None
    other: str | None = None
    customer: str | None = None
    bins: int = Field(10, ge=2, le=30)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["sql", "python", "metadata"]
    sql: str | None = Field(None, max_length=10_000)
    parameters: list[str | int | float | None] = Field(default_factory=list, max_length=20)
    op: Operation | None = None
    params: OpParams | None = None
    aggregation: Literal["sum", "count", "avg", "rate", "raw", "metadata"] = "raw"
    title: str = Field("Analysis", max_length=150)
    x: str | None = None
    y: str | None = None
    chart: Literal["bar", "line", "scatter"] = "bar"

    @model_validator(mode="after")
    def check_kind(self) -> "Plan":
        if self.kind == "sql" and not self.sql:
            raise ValueError("A SQL plan needs sql")
        if self.kind == "python" and not (self.op and self.params):
            raise ValueError("A Python plan needs op and params")
        return self
