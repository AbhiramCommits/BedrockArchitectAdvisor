from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    aws_region: str = "us-east-1"
    bedrock_model_id: str = "anthropic.claude-3-5-sonnet-20241022-v2:0"
    database_url: str = "postgresql+psycopg://advisor:advisor@localhost:5434/advisor"
    pricing_cache_ttl_seconds: int = 3600
    use_fake_bedrock: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
