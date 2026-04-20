"""Application settings loaded from environment / .env via pydantic-settings."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    hub_api_key: str = Field(default="change-me-local-dev")
    log_level: str = Field(default="INFO")

    foundry_project_endpoint: str = Field(default="")
    foundry_model_deployment: str = Field(default="gpt-4o-mini")
    foundry_agent_accounts: str = Field(default="retail-account-transactions")
    foundry_agent_loans: str = Field(default="retail-loans-credit")
    foundry_agent_fraud: str = Field(default="retail-fraud-disputes")
    foundry_agent_version: str = Field(default="1")

    applicationinsights_connection_string: str = Field(default="")
    otel_service_name: str = Field(default="agent-hub")

    @property
    def telemetry_enabled(self) -> bool:
        return bool(self.applicationinsights_connection_string)

    @property
    def foundry_enabled(self) -> bool:
        return bool(self.foundry_project_endpoint)


@lru_cache
def get_settings() -> Settings:
    return Settings()
