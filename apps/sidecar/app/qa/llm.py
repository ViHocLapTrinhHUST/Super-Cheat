"""LLM provider adapters. Every caller goes through this module (constitution rule 4)."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel, Field

from .prompts import SUMMARY_PROMPT, SYSTEM_PROMPT, build_user_message, format_transcript


class LLMError(Exception):
    """Error with a stable code the UI understands (see plan.md)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class AskRequest:
    question: str
    language: str | None = None
    role: str | None = None
    transcript: list[tuple[str, str]] = field(default_factory=list)
    screenshot_jpeg_b64: str | None = None


class ActionItem(BaseModel):
    content: str
    owner: str | None = None
    due_hint: str | None = None


class MeetingSummary(BaseModel):
    overview: str = Field(description="2-4 câu tóm tắt cuộc họp")
    key_points: list[str]
    action_items: list[ActionItem]


class LLMProvider(Protocol):
    model: str

    def stream(self, req: AskRequest) -> AsyncIterator[str]: ...

    async def summarize(self, transcript: list[tuple[str, str]]) -> MeetingSummary: ...

    async def check(self) -> None: ...


def _user_content(req: AskRequest) -> list[dict] | str:
    text = build_user_message(req.question, req.language, req.role, req.transcript)
    if not req.screenshot_jpeg_b64:
        return text
    return [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": req.screenshot_jpeg_b64}},
        {"type": "text", "text": "Ảnh trên là màn hình hiện tại của người dùng trong cuộc họp.\n" + text},
    ]


class AnthropicProvider:
    """Claude via the official `anthropic` SDK."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        import anthropic

        self._a = anthropic
        self.model = model or os.getenv("SUPERCHEAT_MODEL", "claude-opus-5-5")
        try:
            # Without api_key: ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile.
            self._client = (
                anthropic.AsyncAnthropic(api_key=api_key, timeout=30.0) if api_key else anthropic.AsyncAnthropic(timeout=30.0)
            )
        except anthropic.AnthropicError as e:
            raise LLMError("KEY_MISSING", "Chưa có API key. Nhập key trong Cài đặt hoặc chạy `ant auth login`.") from e

    def _map(self, e: Exception) -> LLMError:
        a = self._a
        if isinstance(e, a.CredentialsError):
            return LLMError("KEY_MISSING", "Chưa có API key. Nhập key trong Cài đặt hoặc chạy `ant auth login`.")
        if isinstance(e, (a.AuthenticationError, a.PermissionDeniedError)):
            return LLMError("KEY_INVALID", "API key không hợp lệ, hết hạn hoặc không có quyền dùng model này.")
        if isinstance(e, a.RateLimitError):
            return LLMError("RATE_LIMITED", "Nhà cung cấp đang giới hạn tốc độ, thử lại sau.")
        if isinstance(e, a.APITimeoutError):
            return LLMError("LLM_TIMEOUT", "Không nhận được phản hồi kịp thời.")
        if isinstance(e, a.APIStatusError):
            return LLMError("LLM_ERROR", f"Lỗi từ nhà cung cấp (HTTP {e.status_code}).")
        if isinstance(e, a.APIConnectionError):
            return LLMError("LLM_ERROR", "Không kết nối được tới nhà cung cấp.")
        if isinstance(e, a.AnthropicError):
            return LLMError("KEY_MISSING", str(e))
        return LLMError("LLM_ERROR", str(e))

    async def stream(self, req: AskRequest) -> AsyncIterator[str]:
        try:
            async with self._client.beta.messages.stream(
                model=self.model,
                max_tokens=2048,
                # Latency matters more than depth for live answers.
                output_config={"effort": "low"},
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": _user_content(req)}],
                # Server-side fallback if the request is declined by a safety classifier.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
                if final.stop_reason == "refusal":
                    raise LLMError("REFUSED", "Mô hình từ chối trả lời câu hỏi này.")
        except LLMError:
            raise
        except Exception as e:  # noqa: BLE001 - mapped to stable codes
            raise self._map(e) from e

    async def summarize(self, transcript: list[tuple[str, str]]) -> MeetingSummary:
        try:
            resp = await self._client.messages.parse(
                model=self.model,
                max_tokens=16000,
                output_config={"effort": "medium"},
                system=SUMMARY_PROMPT,
                messages=[{"role": "user", "content": f"<transcript>\n{format_transcript(transcript)}\n</transcript>"}],
                output_format=MeetingSummary,
            )
        except Exception as e:  # noqa: BLE001
            raise self._map(e) from e
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            raise LLMError("REFUSED", "Không tạo được tóm tắt cho cuộc họp này.")
        return resp.parsed_output

    async def check(self) -> None:
        """Validate the credential without spending tokens."""
        try:
            await self._client.models.retrieve(self.model)
        except Exception as e:  # noqa: BLE001
            raise self._map(e) from e


class MockProvider:
    """Deterministic provider for development without a key and for tests."""

    model = "mock"

    def __init__(self, delay: float = 0.02):
        self.delay = delay

    async def stream(self, req: AskRequest) -> AsyncIterator[str]:
        q = req.question.strip()
        if q.lower() == "error:key":
            raise LLMError("KEY_INVALID", "API key không hợp lệ (mock).")
        chunks = [
            "- (mock) Ý chính cho: ",
            q[:60],
            "\n- Ví dụ minh hoạ ngắn",
            "\n- Có ảnh màn hình làm ngữ cảnh" if req.screenshot_jpeg_b64 else "\n- Dùng Claude thật: đặt API key trong Cài đặt",
        ]
        for c in chunks:
            await asyncio.sleep(self.delay)
            yield c

    async def summarize(self, transcript: list[tuple[str, str]]) -> MeetingSummary:
        await asyncio.sleep(self.delay)
        return MeetingSummary(
            overview=f"(mock) Cuộc họp có {len(transcript)} lượt nói.",
            key_points=[t for _, t in transcript[:3]],
            action_items=[ActionItem(content="Gửi biên bản họp", owner="Tôi")],
        )

    async def check(self) -> None:
        return None


_api_key: str | None = os.getenv("SUPERCHEAT_API_KEY") or None
_provider: LLMProvider | None = None


def set_api_key(key: str | None) -> None:
    global _api_key, _provider
    _api_key = key or None
    _provider = None


def get_provider() -> LLMProvider:
    global _provider
    if _provider is None:
        name = os.getenv("SUPERCHEAT_LLM_PROVIDER", "anthropic").lower()
        _provider = MockProvider() if name == "mock" else AnthropicProvider(api_key=_api_key)
    return _provider


def make_provider(api_key: str | None = None) -> LLMProvider:
    name = os.getenv("SUPERCHEAT_LLM_PROVIDER", "anthropic").lower()
    return MockProvider() if name == "mock" else AnthropicProvider(api_key=api_key or _api_key)
