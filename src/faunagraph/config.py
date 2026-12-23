"""Settings, read from environment variables and `.env`."""

from decimal import Decimal
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="FAUNAGRAPH_", extra="ignore", populate_by_name=True
    )

    openai_api_key: SecretStr = Field(
        default=SecretStr(""), validation_alias=AliasChoices("OPENAI_API_KEY")
    )
    neo4j_password: SecretStr = Field(
        default=SecretStr(""), validation_alias=AliasChoices("NEO4J_PASSWORD")
    )
    neo4j_uri: str = "bolt://127.0.0.1:7687"
    qdrant_url: str = "http://127.0.0.1:6333"

    llm_model: str = "gpt-6-luna"
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    daily_limit_usd: Decimal = Field(default=Decimal("0.50"), ge=0)
    total_limit_usd: Decimal = Field(default=Decimal("3.80"), ge=0)
    data_dir: Path = Path("data")

    @property
    def ledger_path(self) -> Path:
        return self.data_dir / "ledger.sqlite3"
