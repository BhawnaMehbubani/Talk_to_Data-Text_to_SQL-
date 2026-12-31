"""Central, validated application settings."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Every tunable value of the application, with safe bounds."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", extra="ignore", frozen=True
    )

    # Models
    llm_model_simple: str = "databricks-gpt-oss-20b"
    llm_model_complex: str = "databricks-gpt-oss-120b"
    llm_timeout_s: float = Field(30.0, gt=0, le=120)
    llm_temperature: float = Field(0.0, ge=0, le=1)
    llm_max_output_tokens: int = Field(4000, ge=1, le=4000)
    llm_label_review_max_tokens: int = Field(4000, ge=1, le=4000)

    # LangSmith (off unless turned on; level L2 filtering always applies)
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_api_url: str = "https://aws.api.smith.langchain.com"
    langsmith_project: str = "dataveda"

    # FinOps
    finops_max_cost_per_call_usd: float = Field(0.05, gt=0)
    finops_session_budget_usd: float = Field(1.0, gt=0)
    finops_global_budget_usd: float = Field(10.0, gt=0)  # [Enhancement]
    finops_warn_at_pct: int = Field(80, ge=1, le=100)

    # Server
    app_host: str = "127.0.0.1"
    app_port: int = Field(8000, ge=1, le=65535)

    # Input limits
    max_upload_bytes: int = Field(25 * 1024 * 1024, gt=0)
    max_tables: int = Field(10, gt=0)
    max_rows_per_table: int = Field(50_000, gt=0)
    max_columns_per_table: int = Field(100, gt=0)
    max_cell_chars: int = Field(5_000, gt=0)
    max_question_chars: int = Field(2_000, gt=0)

    # Execution limits
    max_result_rows: int = Field(500, gt=0)
    sql_timeout_s: float = Field(2.0, gt=0)
    sql_max_vm_instructions: int = Field(2_000_000, gt=0)

    # Local state limits
    max_sessions: int = Field(32, gt=0)
    session_idle_hours: int = Field(8, gt=0)
    max_answers_per_session: int = Field(50, gt=0)
    cache_max_entries: int = Field(200, gt=0)

    @model_validator(mode="after")
    def check_budget_order(self) -> "Settings":
        """Reject budgets that contradict each other."""
        if not (
            self.finops_max_cost_per_call_usd
            <= self.finops_session_budget_usd
            <= self.finops_global_budget_usd
        ):
            raise ValueError("Budgets must satisfy: per call <= session <= global")
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Read explicit arguments, then the project .env. Ignore shell variables."""
        return init_settings, dotenv_settings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return one cached Settings object for the whole process."""
    return Settings()
