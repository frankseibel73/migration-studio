from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")

    sql_host: str = "sqlserver"
    sql_port: int = 1433
    sql_user: str = "sa"
    sql_password: str = Field(
        default="Migr8tion!Demo",
        validation_alias=AliasChoices("MSSQL_SA_PASSWORD", "sql_password"),
    )
    studio_db: str = "MigrationStudio"
    data_dir: Path = Path("/data")
    db_dir: Path = Path("/srv/db")
    web_dir: Path = Path("/srv/web")  # built frontend (Dockerfile `web` stage)
    app_secret_key: str | None = None
    anthropic_api_key: str | None = None

    @field_validator("app_secret_key", "anthropic_api_key", mode="before")
    @classmethod
    def _empty_to_none(cls, v):
        return v or None


@lru_cache
def get_settings() -> Settings:
    return Settings()
