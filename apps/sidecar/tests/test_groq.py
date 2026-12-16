import asyncio
import json

import httpx
import pytest

from app.qa.llm import AskRequest, GroqProvider, LLMError, MeetingSummary


def test_groq_missing_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    p = GroqProvider(api_key=None)
    with pytest.raises(LLMError) as exc:
        asyncio.run(p.check())
    assert exc.value.code == "KEY_MISSING"


def test_groq_stream_summarize_and_check(monkeypatch):
    sse_payload = (
        'data: {"choices":[{"delta":{"content":"- Point 1\\n"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"- Point 2"}}]}\n\n'
        "data: [DONE]\n\n"
    )
    summary_json = json.dumps(
        {
            "overview": "Quick technical interview about OOP.",
            "key_points": ["Inheritance promotes reuse"],
            "action_items": [{"content": "Send follow-up", "owner": "Me", "due_hint": None}],
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer gsk_test_key"
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "llama-3.3-70b-versatile"}]})
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            if body.get("stream"):
                return httpx.Response(200, content=sse_payload.encode("utf-8"), headers={"content-type": "text/event-stream"})
            return httpx.Response(200, json={"choices": [{"message": {"content": summary_json}}]})
        return httpx.Response(404, text="not found")

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=transport, **kw))

    p = GroqProvider(api_key="gsk_test_key")

    async def run():
        await p.check()
        chunks = [c async for c in p.stream(AskRequest(question="What is inheritance?"))]
        summary = await p.summarize([("them", "What is inheritance?"), ("me", "Reusing class properties.")])
        return chunks, summary

    chunks, summary = asyncio.run(run())
    assert "".join(chunks) == "- Point 1\n- Point 2"
    assert isinstance(summary, MeetingSummary)
    assert summary.overview == "Quick technical interview about OOP."


def test_groq_503_fallback(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "llama-3.1-8b-instant"}]})
        body = json.loads(request.content.decode("utf-8"))
        if body["model"] == "llama-3.3-70b-versatile":
            return httpx.Response(503, json={"error": {"message": "overloaded"}})
        sse = 'data: {"choices":[{"delta":{"content":"Fast fallback"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=transport, **kw))

    p = GroqProvider(api_key="gsk_test")

    async def run():
        return [c async for c in p.stream(AskRequest(question="Hi"))]

    assert "".join(asyncio.run(run())) == "Fast fallback"
    assert p.model == "llama-3.1-8b-instant"
