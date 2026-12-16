"""User settings (US-10). The API key is NOT stored here; the main process keeps it in the
OS keychain and hands it to the sidecar in memory."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Settings(BaseModel):
    language: Literal["auto", "en", "vi"] = "en"
    llm_provider: Literal["groq", "gemini", "anthropic"] = "gemini"
    role_prompt: str = Field(default="", max_length=1000)
    auto_answer: bool = True
    screen_context: bool = False
    hide_from_share: bool = True
    opacity: float = Field(default=0.88, ge=0.4, le=1.0)
    whisper_model: Literal["tiny", "base", "small", "medium"] = "small"
    retention_days: int = Field(default=90, ge=1, le=3650)


class SettingsPatch(BaseModel):
    language: Literal["auto", "en", "vi"] | None = None
    llm_provider: Literal["groq", "gemini", "anthropic"] | None = None
    role_prompt: str | None = Field(default=None, max_length=1000)
    auto_answer: bool | None = None
    screen_context: bool | None = None
    hide_from_share: bool | None = None
    opacity: float | None = Field(default=None, ge=0.4, le=1.0)
    whisper_model: Literal["tiny", "base", "small", "medium"] | None = None
    retention_days: int | None = Field(default=None, ge=1, le=3650)


def load(store) -> Settings:
    stored = store.get_settings()
    return Settings(**{k: v for k, v in stored.items() if k in Settings.model_fields})


def save(store, patch: SettingsPatch) -> Settings:
    values = patch.model_dump(exclude_none=True)
    store.put_settings(values)
    return load(store)
