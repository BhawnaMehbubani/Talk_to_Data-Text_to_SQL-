"""LangSmith tracing that sends only allowlisted fields (level L2)."""

from collections.abc import Callable

# Anything not named here (rows, findings, messages, statistics) is dropped.
TEXT_FIELDS = ("question", "sql", "status", "path", "rule", "model", "kind", "op", "title")
NUMBER_FIELDS = ("row_count", "repair_count", "input_tokens", "output_tokens")


def schema_names(schema: object) -> dict[str, list[str]]:
    """Reduce a schema context to table and column names only."""
    if not isinstance(schema, dict):
        return {}
    return {
        str(table["name"]): [str(column["name"]) for column in table["columns"]]
        for table in schema.get("tables", [])
    }


def safe_payload(data: object, redactor: Callable[[str], str]) -> dict:
    """Keep allowlisted fields, redacting every string."""
    if not isinstance(data, dict):
        return {}
    safe: dict = {}
    for key in TEXT_FIELDS:
        if isinstance(data.get(key), str):
            safe[key] = redactor(data[key])
    for key in NUMBER_FIELDS:
        if isinstance(data.get(key), int):
            safe[key] = data[key]
    names = schema_names(data.get("schema"))
    if names:
        safe["schema"] = {
            redactor(table): [redactor(column) for column in columns]
            for table, columns in names.items()
        }
    return safe


def build_client(api_key: str, api_url: str, redactor: Callable[[str], str]):
    """A LangSmith client that filters all inputs and outputs before sending."""
    from langsmith import Client

    def hide(data: dict) -> dict:
        return safe_payload(data, redactor)

    # Error text is not covered by these filters: traced code must not raise
    # exceptions that contain data values.
    return Client(api_key=api_key, api_url=api_url, hide_inputs=hide, hide_outputs=hide)


def traced(client, project: str):
    """Trace a block with the filtered client, or make sure nothing is traced."""
    from langsmith import tracing_context

    if client is None:
        return tracing_context(enabled=False)
    return tracing_context(enabled=True, client=client, project_name=project)


def tracer_from_secret(dbutils, api_url: str, redactor: Callable[[str], str]):
    """Notebook helper: build the filtered client from the Databricks secret."""
    key = dbutils.secrets.get("dataveda", "langsmith_api_key")
    return build_client(key, api_url, redactor)