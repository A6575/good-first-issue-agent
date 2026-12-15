"""Configuración del backend, leída de variables de entorno."""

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
        """Orígenes CORS normalizados.

        El navegador manda el origen en minúsculas y sin barra final; comparar
        en crudo rompe el CORS por una mayúscula.
        """
        return [
            o.strip().rstrip("/").lower()
            for o in self.allowed_origins.split(",")
            if o.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
