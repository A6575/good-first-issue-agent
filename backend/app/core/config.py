"""Backend configuration, read from environment variables."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    github_token: str = ""
    database_url: str = ""
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    allowed_origins: str = "http://localhost:4321"
    daily_llm_budget: int = 30
    ip_daily_limit: int = 5
    snapshot_llm_budget: int = 30
    ip_hash_salt: str = ""
    sqlite_fallback_path: str = "dev.db"

    @property
    def origins(self) -> list[str]:
        """Normalized CORS origins.

        Browsers send the origin in lowercase and without a trailing slash, so
        comparing the raw value breaks CORS on a single capital letter.
        """
        return [
            o.strip().rstrip("/").lower()
            for o in self.allowed_origins.split(",")
            if o.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
