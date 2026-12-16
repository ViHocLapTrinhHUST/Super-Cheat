"""LLM provider adapters. Every caller goes through this module (constitution rule 4)."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol

import httpx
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
        {"type": "text", "text": "The image above shows the user's current screen during the meeting.\n" + text},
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
            raise LLMError("KEY_MISSING", "Missing Claude API key. Add your key in Settings.") from e

    def _map(self, e: Exception) -> LLMError:
        a = self._a
        if isinstance(e, a.CredentialsError):
            return LLMError("KEY_MISSING", "Missing Claude API key. Add your key in Settings.")
        if isinstance(e, (a.AuthenticationError, a.PermissionDeniedError)):
            return LLMError("KEY_INVALID", "Invalid, expired, or unauthorized API key for this model.")
        if isinstance(e, a.RateLimitError):
            return LLMError("RATE_LIMITED", "Rate limited by provider. Please try again shortly.")
        if isinstance(e, a.APITimeoutError):
            return LLMError("LLM_TIMEOUT", "Provider did not respond in time.")
        if isinstance(e, a.APIStatusError):
            return LLMError("LLM_ERROR", f"Provider error (HTTP {e.status_code}).")
        if isinstance(e, a.APIConnectionError):
            return LLMError("LLM_ERROR", "Could not connect to provider.")
        if isinstance(e, a.AnthropicError):
            if "Could not resolve authentication method" in str(e):
                return LLMError("KEY_MISSING", "Missing Claude API key. Add your key in Settings or switch to Gemini.")
            return LLMError("KEY_MISSING", str(e))
        if "Could not resolve authentication method" in str(e):
            return LLMError("KEY_MISSING", "Missing Claude API key. Add your key in Settings or switch to Gemini.")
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


GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = "gemini-flash-lite-latest"

_SUMMARY_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "overview": {"type": "STRING", "description": "2-4 câu tóm tắt cuộc họp"},
        "key_points": {"type": "ARRAY", "items": {"type": "STRING"}},
        "action_items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "content": {"type": "STRING"},
                    "owner": {"type": "STRING", "nullable": True},
                    "due_hint": {"type": "STRING", "nullable": True},
                },
                "required": ["content"],
            },
        },
    },
    "required": ["overview", "key_points", "action_items"],
}


class GeminiProvider:
    """Google Gemini via the official Generative Language REST API (supports free-tier AI Studio keys)."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self._api_key = (api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip() or None
        self.model = model or os.getenv("SUPERCHEAT_GEMINI_MODEL") or DEFAULT_GEMINI_MODEL

    def _require_key(self) -> str:
        if not self._api_key:
            raise LLMError(
                "KEY_MISSING",
                "Missing Gemini API key. Create a free key at aistudio.google.com/apikey and add it in Settings.",
            )
        return self._api_key

    def _map_status(self, status_code: int, body_text: str) -> LLMError:
        lower = body_text.lower()
        detail = ""
        try:
            err_obj = json.loads(body_text).get("error") or {}
            detail = str(err_obj.get("message") or "").strip()
        except Exception:  # noqa: BLE001
            pass
        if status_code in (401, 403) or (status_code == 400 and ("api_key_invalid" in lower or "api key not valid" in lower)):
            return LLMError("KEY_INVALID", "Invalid or unauthorized Gemini API key for this model.")
        if status_code == 429:
            return LLMError("RATE_LIMITED", "Gemini rate limit reached (free tier quota). Try again in a few seconds.")
        if status_code == 404:
            return LLMError("LLM_ERROR", f"Gemini model `{self.model}` not found.")
        if status_code == 503:
            return LLMError("LLM_ERROR", "Gemini server is temporarily overloaded (HTTP 503). Please retry.")
        suffix = f": {detail[:160]}" if detail else ""
        return LLMError("LLM_ERROR", f"Gemini error (HTTP {status_code}){suffix}.")

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._require_key(), "Content-Type": "application/json"}

    def _user_parts(self, req: AskRequest) -> list[dict]:
        text = build_user_message(req.question, req.language, req.role, req.transcript)
        if not req.screenshot_jpeg_b64:
            return [{"text": text}]
        return [
            {"inline_data": {"mime_type": "image/jpeg", "data": req.screenshot_jpeg_b64}},
            {"text": "The image above shows the user's current screen during the meeting.\n" + text},
        ]

    async def _discover_models(self, client: httpx.AsyncClient, exclude: set[str]) -> list[str]:
        """Query available models for this API key and rank active Flash models."""
        resp = await client.get(f"{GEMINI_API_BASE}/models", params={"pageSize": 100}, headers=self._headers())
        if resp.status_code >= 400:
            return []
        models = resp.json().get("models") or []
        names: list[str] = []
        for m in models:
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            raw_name = str(m.get("name") or "")
            name = raw_name.removeprefix("models/")
            if name and name not in exclude:
                names.append(name)
        if not names:
            return []

        bad = ("embedding", "aqa", "imagen", "veo", "tts", "audio", "image", "robotics", "computer-use")

        def score(n: str) -> tuple[int, str]:
            low = n.lower()
            if any(b in low for b in bad):
                return (0, low)
            if low == "gemini-flash-lite-latest":
                return (100, low)
            if low == "gemini-flash-latest":
                return (95, low)
            if low.startswith("gemini-") and "flash-lite" in low and "preview" not in low and "exp" not in low:
                return (92, low)
            if low.startswith("gemini-") and "flash" in low and "lite" not in low and "preview" not in low and "exp" not in low:
                return (88, low)
            if low.startswith("gemini-") and "flash" in low:
                return (80, low)
            if low.startswith("gemini-"):
                return (50, low)
            return (10, low)

        ranked = [n for n in sorted(names, key=score, reverse=True) if score(n)[0] > 0]
        return ranked

    async def _discover_model(self, client: httpx.AsyncClient, exclude: set[str] | None = None) -> str | None:
        ranked = await self._discover_models(client, exclude if exclude is not None else {self.model})
        if not ranked:
            return None
        self.model = ranked[0]
        return ranked[0]

    def _thinking_config(self) -> dict:
        if "2.5" in self.model:
            return {"thinkingBudget": 0}
        return {"thinkingLevel": "minimal"}

    async def stream(self, req: AskRequest) -> AsyncIterator[str]:
        headers = self._headers()
        tried: set[str] = set()
        fallback_queue: list[str] | None = None
        use_thinking = True
        last_err: LLMError | None = None
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
                for _ in range(5):
                    model = self.model
                    gen_cfg: dict = {"maxOutputTokens": 2048, "temperature": 0.4}
                    if use_thinking:
                        gen_cfg["thinkingConfig"] = self._thinking_config()
                    payload = {
                        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                        "contents": [{"role": "user", "parts": self._user_parts(req)}],
                        "generationConfig": gen_cfg,
                    }
                    url = f"{GEMINI_API_BASE}/models/{model}:streamGenerateContent"
                    try:
                        async with client.stream("POST", url, params={"alt": "sse"}, headers=headers, json=payload) as resp:
                            if resp.status_code == 400 and use_thinking:
                                body = (await resp.aread()).decode("utf-8", errors="ignore")
                                if "thinking" in body.lower():
                                    use_thinking = False
                                    continue
                                raise self._map_status(resp.status_code, body)
                            if resp.status_code in (404, 429, 503):
                                body = (await resp.aread()).decode("utf-8", errors="ignore")
                                last_err = self._map_status(resp.status_code, body)
                                tried.add(model)
                                if fallback_queue is None:
                                    fallback_queue = await self._discover_models(client, tried)
                                next_model = next((m for m in fallback_queue if m not in tried), None)
                                if next_model:
                                    self.model = next_model
                                    use_thinking = True
                                    continue
                                raise last_err
                            if resp.status_code >= 400:
                                body = (await resp.aread()).decode("utf-8", errors="ignore")
                                raise self._map_status(resp.status_code, body)
                            async for line in resp.aiter_lines():
                                if not line.startswith("data:"):
                                    continue
                                raw = line[5:].strip()
                                if not raw or raw == "[DONE]":
                                    continue
                                data = json.loads(raw)
                                candidates = data.get("candidates") or []
                                if not candidates:
                                    block = (data.get("promptFeedback") or {}).get("blockReason")
                                    if block:
                                        raise LLMError("REFUSED", "Gemini declined to answer this question.")
                                    continue
                                cand = candidates[0]
                                parts = (cand.get("content") or {}).get("parts") or []
                                for part in parts:
                                    if part.get("thought"):
                                        continue
                                    text = part.get("text")
                                    if text:
                                        yield text
                                if cand.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
                                    raise LLMError("REFUSED", "Gemini declined to answer this question.")
                            return
                    except httpx.TimeoutException as e:
                        last_err = LLMError("LLM_TIMEOUT", "Gemini did not respond in time.")
                        tried.add(model)
                        if fallback_queue is None:
                            fallback_queue = await self._discover_models(client, tried)
                        next_model = next((m for m in fallback_queue if m not in tried), None)
                        if next_model:
                            self.model = next_model
                            use_thinking = True
                            continue
                        raise last_err from e
                if last_err:
                    raise last_err
        except LLMError:
            raise
        except httpx.TimeoutException as e:
            raise LLMError("LLM_TIMEOUT", "Gemini did not respond in time.") from e
        except httpx.HTTPError as e:
            raise LLMError("LLM_ERROR", "Could not connect to Gemini.") from e

    async def summarize(self, transcript: list[tuple[str, str]]) -> MeetingSummary:
        headers = self._headers()
        tried: set[str] = set()
        fallback_queue: list[str] | None = None
        use_thinking = True
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=10.0)) as client:
                data = None
                for _ in range(5):
                    model = self.model
                    gen_cfg: dict = {
                        "maxOutputTokens": 8192,
                        "temperature": 0.2,
                        "responseMimeType": "application/json",
                        "responseSchema": _SUMMARY_SCHEMA,
                    }
                    if use_thinking:
                        gen_cfg["thinkingConfig"] = self._thinking_config()
                    payload = {
                        "system_instruction": {"parts": [{"text": SUMMARY_PROMPT}]},
                        "contents": [{"role": "user", "parts": [{"text": f"<transcript>\n{format_transcript(transcript)}\n</transcript>"}]}],
                        "generationConfig": gen_cfg,
                    }
                    url = f"{GEMINI_API_BASE}/models/{model}:generateContent"
                    resp = await client.post(url, headers=headers, json=payload)
                    if resp.status_code == 400 and use_thinking and "thinking" in resp.text.lower():
                        use_thinking = False
                        continue
                    if resp.status_code in (404, 429, 503):
                        last_err = self._map_status(resp.status_code, resp.text)
                        tried.add(model)
                        if fallback_queue is None:
                            fallback_queue = await self._discover_models(client, tried)
                        next_model = next((m for m in fallback_queue if m not in tried), None)
                        if next_model:
                            self.model = next_model
                            use_thinking = True
                            continue
                        raise last_err
                    if resp.status_code >= 400:
                        raise self._map_status(resp.status_code, resp.text)
                    data = resp.json()
                    break
        except LLMError:
            raise
        except httpx.TimeoutException as e:
            raise LLMError("LLM_TIMEOUT", "Gemini timed out while summarizing.") from e
        except httpx.HTTPError as e:
            raise LLMError("LLM_ERROR", "Could not connect to Gemini.") from e

        candidates = (data or {}).get("candidates") or []
        if not candidates:
            raise LLMError("REFUSED", "Could not generate a summary for this meeting.")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        raw_json = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        if not raw_json:
            raise LLMError("REFUSED", "Could not generate a summary for this meeting.")
        try:
            return MeetingSummary.model_validate_json(raw_json)
        except Exception as e:  # noqa: BLE001
            raise LLMError("LLM_ERROR", "Gemini returned an invalid summary format.") from e

    async def check(self) -> None:
        """Validate the Gemini API key without spending tokens."""
        headers = self._headers()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=10.0)) as client:
                for attempt in range(2):
                    url = f"{GEMINI_API_BASE}/models/{self.model}"
                    resp = await client.get(url, headers=headers)
                    if resp.status_code == 404 and attempt == 0 and await self._discover_model(client):
                        continue
                    if resp.status_code >= 400:
                        raise self._map_status(resp.status_code, resp.text)
                    return
        except LLMError:
            raise
        except httpx.TimeoutException as e:
            raise LLMError("LLM_TIMEOUT", "Timed out connecting to Gemini to validate key.") from e
        except httpx.HTTPError as e:
            raise LLMError("LLM_ERROR", "Could not connect to Gemini.") from e


GROQ_API_BASE = "https://api.groq.com/openai/v1"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
DEFAULT_GROQ_VISION_MODEL = "meta-llama/llama-4-scout-17b-16e-instruct"


class GroqProvider:
    """Groq LPU ultra-low-latency provider (OpenAI-compatible API, free tier at console.groq.com)."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self._api_key = (api_key or os.getenv("GROQ_API_KEY") or "").strip() or None
        self.model = model or os.getenv("SUPERCHEAT_GROQ_MODEL") or DEFAULT_GROQ_MODEL
        self._vision_model = os.getenv("SUPERCHEAT_GROQ_VISION_MODEL") or DEFAULT_GROQ_VISION_MODEL

    def _require_key(self) -> str:
        if not self._api_key:
            raise LLMError(
                "KEY_MISSING",
                "Missing Groq API key. Create a free key at console.groq.com/keys and add it in Settings.",
            )
        return self._api_key

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._require_key()}", "Content-Type": "application/json"}

    def _map_status(self, status_code: int, body_text: str) -> LLMError:
        detail = ""
        try:
            err_obj = json.loads(body_text).get("error") or {}
            detail = str(err_obj.get("message") or "").strip()
        except Exception:  # noqa: BLE001
            pass
        if status_code in (401, 403):
            return LLMError("KEY_INVALID", "Invalid or unauthorized Groq API key.")
        if status_code == 429:
            return LLMError("RATE_LIMITED", "Groq rate limit reached. Try again in a few seconds.")
        if status_code == 404:
            return LLMError("LLM_ERROR", f"Groq model `{self.model}` not found.")
        if status_code == 503:
            return LLMError("LLM_ERROR", "Groq server is temporarily busy (HTTP 503). Please retry.")
        suffix = f": {detail[:160]}" if detail else ""
        return LLMError("LLM_ERROR", f"Groq error (HTTP {status_code}){suffix}.")

    async def _discover_models(self, client: httpx.AsyncClient, exclude: set[str], vision: bool = False) -> list[str]:
        resp = await client.get(f"{GROQ_API_BASE}/models", headers=self._headers())
        if resp.status_code >= 400:
            return []
        items = resp.json().get("data") or []
        names = [str(m.get("id") or "") for m in items if m.get("id") and str(m.get("id")) not in exclude]
        bad = ("whisper", "guard", "tts", "orpheus", "playai", "distil", "safeguard", "prompt-guard")

        def score(n: str) -> tuple[int, str]:
            low = n.lower()
            if any(b in low for b in bad):
                return (0, low)
            if vision:
                if "llama-4" in low or "vision" in low:
                    return (100, low)
                return (0, low)
            if low == "llama-3.3-70b-versatile":
                return (100, low)
            if low == "llama-3.1-8b-instant":
                return (95, low)
            if "llama-4" in low:
                return (90, low)
            if "llama-3" in low or "qwen" in low:
                return (80, low)
            return (40, low)

        return [n for n in sorted(names, key=score, reverse=True) if score(n)[0] > 0]

    def _user_content(self, req: AskRequest, include_image: bool) -> list[dict] | str:
        text = build_user_message(req.question, req.language, req.role, req.transcript)
        if not include_image or not req.screenshot_jpeg_b64:
            return text
        return [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{req.screenshot_jpeg_b64}"}},
            {"type": "text", "text": "The image above shows the user's current screen during the meeting.\n" + text},
        ]

    async def stream(self, req: AskRequest) -> AsyncIterator[str]:
        headers = self._headers()
        use_vision = bool(req.screenshot_jpeg_b64)
        active_model = self._vision_model if use_vision else self.model
        tried: set[str] = set()
        fallback_queue: list[str] | None = None
        last_err: LLMError | None = None
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
                for _ in range(4):
                    payload = {
                        "model": active_model,
                        "stream": True,
                        "max_tokens": 1024,
                        "temperature": 0.4,
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": self._user_content(req, use_vision)},
                        ],
                    }
                    async with client.stream("POST", f"{GROQ_API_BASE}/chat/completions", headers=headers, json=payload) as resp:
                        if resp.status_code in (400, 404, 429, 503):
                            body = (await resp.aread()).decode("utf-8", errors="ignore")
                            last_err = self._map_status(resp.status_code, body)
                            if resp.status_code == 400 and use_vision:
                                # Vision model rejected image/model: fall back to ultra-fast text model.
                                use_vision = False
                                active_model = self.model
                                continue
                            if resp.status_code in (404, 429, 503):
                                tried.add(active_model)
                                if fallback_queue is None:
                                    fallback_queue = await self._discover_models(client, tried, vision=use_vision)
                                next_m = next((m for m in fallback_queue if m not in tried), None)
                                if next_m:
                                    active_model = next_m
                                    if not use_vision:
                                        self.model = next_m
                                    continue
                            raise last_err
                        if resp.status_code >= 400:
                            body = (await resp.aread()).decode("utf-8", errors="ignore")
                            raise self._map_status(resp.status_code, body)
                        async for line in resp.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            raw = line[5:].strip()
                            if not raw or raw == "[DONE]":
                                continue
                            data = json.loads(raw)
                            choices = data.get("choices") or []
                            if not choices:
                                continue
                            delta = (choices[0].get("delta") or {}).get("content")
                            if delta:
                                yield delta
                        return
                if last_err:
                    raise last_err
        except LLMError:
            raise
        except httpx.TimeoutException as e:
            raise LLMError("LLM_TIMEOUT", "Groq did not respond in time.") from e
        except httpx.HTTPError as e:
            raise LLMError("LLM_ERROR", "Could not connect to Groq.") from e

    async def summarize(self, transcript: list[tuple[str, str]]) -> MeetingSummary:
        headers = self._headers()
        sys_prompt = (
            SUMMARY_PROMPT
            + '\nReturn ONLY valid JSON matching: {"overview": string, "key_points": string[], '
            '"action_items": [{"content": string, "owner": string|null, "due_hint": string|null}]}.'
        )
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "max_tokens": 4096,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": f"<transcript>\n{format_transcript(transcript)}\n</transcript>"},
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=10.0)) as client:
                resp = await client.post(f"{GROQ_API_BASE}/chat/completions", headers=headers, json=payload)
                if resp.status_code >= 400:
                    raise self._map_status(resp.status_code, resp.text)
                data = resp.json()
        except LLMError:
            raise
        except httpx.TimeoutException as e:
            raise LLMError("LLM_TIMEOUT", "Groq timed out while summarizing.") from e
        except httpx.HTTPError as e:
            raise LLMError("LLM_ERROR", "Could not connect to Groq.") from e

        choices = data.get("choices") or []
        raw_json = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
        if not raw_json:
            raise LLMError("REFUSED", "Could not generate a summary for this meeting.")
        try:
            return MeetingSummary.model_validate_json(raw_json)
        except Exception as e:  # noqa: BLE001
            raise LLMError("LLM_ERROR", "Groq returned an invalid summary format.") from e

    async def check(self) -> None:
        """Validate the Groq API key without spending tokens."""
        headers = self._headers()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=10.0)) as client:
                resp = await client.get(f"{GROQ_API_BASE}/models", headers=headers)
                if resp.status_code >= 400:
                    raise self._map_status(resp.status_code, resp.text)
        except LLMError:
            raise
        except httpx.TimeoutException as e:
            raise LLMError("LLM_TIMEOUT", "Timed out connecting to Groq to validate key.") from e
        except httpx.HTTPError as e:
            raise LLMError("LLM_ERROR", "Could not connect to Groq.") from e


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
_provider_name: str = "gemini"
_provider: LLMProvider | None = None


def set_api_key(key: str | None) -> None:
    global _api_key, _provider
    _api_key = key or None
    _provider = None


def set_provider_name(name: str) -> None:
    global _provider_name, _provider
    normalized = (name or "gemini").lower()
    if normalized != _provider_name:
        _provider_name = normalized
        _provider = None


def active_provider_name() -> str:
    env = (os.getenv("SUPERCHEAT_LLM_PROVIDER") or "").strip().lower()
    return env or _provider_name


def active_model_name() -> str:
    name = active_provider_name()
    if name == "mock":
        return "mock"
    if name == "groq":
        return os.getenv("SUPERCHEAT_GROQ_MODEL") or DEFAULT_GROQ_MODEL
    if name == "gemini":
        return os.getenv("SUPERCHEAT_GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    return os.getenv("SUPERCHEAT_MODEL", "claude-opus-5-5")


def _build_provider(name: str, api_key: str | None) -> LLMProvider:
    if name == "mock":
        return MockProvider()
    if name == "groq":
        return GroqProvider(api_key=api_key)
    if name == "gemini":
        return GeminiProvider(api_key=api_key)
    return AnthropicProvider(api_key=api_key)


def get_provider() -> LLMProvider:
    global _provider
    if _provider is None:
        _provider = _build_provider(active_provider_name(), _api_key)
    return _provider


def make_provider(api_key: str | None = None, provider_name: str | None = None) -> LLMProvider:
    env = (os.getenv("SUPERCHEAT_LLM_PROVIDER") or "").strip().lower()
    name = env or (provider_name or _provider_name).lower()
    return _build_provider(name, api_key if api_key is not None else _api_key)
