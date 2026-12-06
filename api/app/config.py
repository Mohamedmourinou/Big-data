from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    mongo_url: str = "mongodb://localhost:27018"
    mongo_db: str = "foodalt"
    # Ranking strategy published to MongoDB (see evals/ for the comparison).
    strategy: str = "balanced"
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3001"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
