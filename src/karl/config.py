"""Settings, read from the environment or a local .env file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="KARL_", extra="ignore")

    database_url: str = "postgresql+psycopg://karl:karl@localhost:5432/karl"
    demo_dir: Path = Path("demo")

    # Without a key Karl runs in demo mode: scripted answers for the demo questions, no model call, no cost.
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-sonnet-5-5"
    input_usd_per_m: float = 2.0  # check the current price of the model you choose
    output_usd_per_m: float = 10.0

    owner_token: SecretStr | None = None  # the owner's key for the MCP server; colleagues get their own keys

    answer_max_usd: float = 0.05  # what one answer may cost
    daily_cap_usd: float = 2.0  # all answers of the last 24 hours
    key_daily_cap_usd: float = 0.5  # one colleague, last 24 hours

    documents_per_answer: int = 8
    support_threshold: float = (
        0.5  # below: the quote does not carry the sentence, so it is not shown as a fact
    )

    @property
    def demo_mode(self) -> bool:
        return self.anthropic_api_key is None


@lru_cache
def get_settings() -> Settings:
    return Settings()
