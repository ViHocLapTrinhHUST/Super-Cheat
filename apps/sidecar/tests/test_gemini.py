import asyncio
import json

import httpx
import pytest

from app.qa.llm import AskRequest, GeminiProvider, LLMError, MeetingSummary


def test_gemini_missing_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    p = GeminiProvider(api_key=None)
    with pytest.raises(LLMError) as exc:
        asyncio.run(p.check())
    assert exc.value.code == "KEY_MISSING"


def test_gemini_stream_and_summarize(monkeypatch):
    sse_payload = (
        'data: {"candidates":[{"content":{"parts":[{"text":"Ý chính 1\\n"}]}}]}\n\n'
        'data: {"candidates":[{"content":{"parts":[{"text":"Ý chính 2"}]},"finishReason":"STOP"}]}\n\n'
    )
    summary_json = json.dumps(
        {
            "overview": "Cuộc họp ngắn về hệ thống.",
            "key_points": ["Chọn Gemini API"],
            "action_items": [{"content": "Nhập key", "owner": "Tôi", "due_hint": None}],
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-goog-api-key") == "AIza-test-key"
        if request.url.path.endswith(":streamGenerateContent"):
            return httpx.Response(200, content=sse_payload.encode("utf-8"), headers={"content-type": "text/event-stream"})
        if request.url.path.endswith(":generateContent"):
            body = {"candidates": [{"content": {"parts": [{"text": summary_json}]}}]}
            return httpx.Response(200, json=body)
        if request.method == "GET" and "/models/" in request.url.path:
            return httpx.Response(200, json={"name": "models/gemini-2.5-flash"})
        return httpx.Response(404, text="not found")

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=transport, **kw))

    p = GeminiProvider(api_key="AIza-test-key")

    async def run():
        await p.check()
        chunks = [c async for c in p.stream(AskRequest(question="Indexing là gì?"))]
        summary = await p.summarize([("them", "Dùng AI nào?"), ("me", "Dùng Gemini.")])
        return chunks, summary

    chunks, summary = asyncio.run(run())
    assert "".join(chunks) == "Ý chính 1\nÝ chính 2"
    assert isinstance(summary, MeetingSummary)
    assert summary.overview == "Cuộc họp ngắn về hệ thống."
    assert summary.action_items[0].content == "Nhập key"


def test_gemini_error_mapping(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-goog-api-key") == "bad":
            return httpx.Response(400, json={"error": {"message": "API key not valid. Please pass a valid API key."}})
        return httpx.Response(429, text="quota exceeded")

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=transport, **kw))

    with pytest.raises(LLMError) as exc1:
        asyncio.run(GeminiProvider(api_key="bad").check())
    assert exc1.value.code == "KEY_INVALID"

    with pytest.raises(LLMError) as exc2:
        asyncio.run(GeminiProvider(api_key="rate").check())
    assert exc2.value.code == "RATE_LIMITED"


def test_gemini_404_auto_discovers_active_model(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models/gemini-old-flash:streamGenerateContent"):
            return httpx.Response(404, text="model not found")
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
                        {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-3.0-pro", "supportedGenerationMethods": ["generateContent"]},
                    ]
                },
            )
        if request.url.path.endswith("/models/gemini-3.5-flash-lite:streamGenerateContent"):
            sse = 'data: {"candidates":[{"content":{"parts":[{"text":"OK fallback"}]},"finishReason":"STOP"}]}\n\n'
            return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})
        return httpx.Response(404, text="unexpected")

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=transport, **kw))

    p = GeminiProvider(api_key="AIza-test", model="gemini-old-flash")

    async def run():
        return [c async for c in p.stream(AskRequest(question="Hi"))]

    chunks = asyncio.run(run())
    assert "".join(chunks) == "OK fallback"
    assert p.model == "gemini-3.5-flash-lite"


def test_gemini_503_falls_back_to_next_model(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models/gemini-flash-latest:streamGenerateContent"):
            return httpx.Response(503, json={"error": {"message": "This model is currently experiencing high demand."}})
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "models/gemini-flash-lite-latest", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-flash-latest", "supportedGenerationMethods": ["generateContent"]},
                    ]
                },
            )
        if request.url.path.endswith("/models/gemini-flash-lite-latest:streamGenerateContent"):
            sse = 'data: {"candidates":[{"content":{"parts":[{"text":"Trả lời nhanh"}]},"finishReason":"STOP"}]}\n\n'
            return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})
        return httpx.Response(404, text="unexpected")

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=transport, **kw))

    p = GeminiProvider(api_key="AIza-test", model="gemini-flash-latest")

    async def run():
        return [c async for c in p.stream(AskRequest(question="Hi"))]

    chunks = asyncio.run(run())
    assert "".join(chunks) == "Trả lời nhanh"
    assert p.model == "gemini-flash-lite-latest"
