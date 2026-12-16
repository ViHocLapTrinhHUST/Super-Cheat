"""SuperCheat local API sidecar. Started by the Electron main process on 127.0.0.1."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import settings as settings_mod
from .db import Store
from .live import LiveSession
from .qa import llm
from .qa.llm import AskRequest, LLMError

TOKEN = os.getenv("SUPERCHEAT_TOKEN") or secrets.token_urlsafe(32)
store: Store | None = None



def get_store() -> Store:
    global store
    if store is None:
        store = Store()
        loaded = settings_mod.load(store)
        store.purge_older_than(loaded.retention_days)
        llm.set_provider_name(loaded.llm_provider)
    return store


async def _preload_stt() -> None:
    from .stt.engine import get_engine, get_partial_engine

    size = settings_mod.load(get_store()).whisper_model
    try:
        await asyncio.to_thread(get_engine, size)
        await asyncio.to_thread(get_partial_engine, size)
    except Exception:  # noqa: BLE001 - the live session reports STT errors itself
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Finish sessions that were interrupted by a crash, and summarise them in the background.
    pending = [asyncio.create_task(_summarize_quietly(sid)) for sid in get_store().close_dangling()]
    # Load (and on first run download) the speech model now, not when the first meeting starts.
    pending.append(asyncio.create_task(_preload_stt()))
    yield
    for t in pending:
        t.cancel()


app = FastAPI(title="SuperCheat sidecar", version="0.3.0", lifespan=lifespan)
# The renderer runs on a dev server or file://; access is gated by the bearer token, not by origin.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


def require_token(authorization: str | None = Header(default=None)) -> None:
    if not authorization or not secrets.compare_digest(authorization, f"Bearer {TOKEN}"):
        raise HTTPException(status_code=401, detail="invalid sidecar token")


auth = [Depends(require_token)]


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ---------- health ----------
def _stt_ready() -> bool:
    from .stt.engine import engine_loaded

    try:
        return engine_loaded(settings_mod.load(get_store()).whisper_model)
    except Exception:  # noqa: BLE001
        return False


@app.get("/api/v1/health")
def health() -> dict:
    get_store()
    return {
        "status": "ok",
        "provider": llm.active_provider_name(),
        "stt": os.getenv("SUPERCHEAT_STT", "whisper"),
        "stt_ready": _stt_ready(),
        "model": llm.active_model_name(),
    }


# ---------- settings & credentials (US-10) ----------
@app.get("/api/v1/settings", dependencies=auth)
def get_settings() -> settings_mod.Settings:
    return settings_mod.load(get_store())


@app.put("/api/v1/settings", dependencies=auth)
def put_settings(patch: settings_mod.SettingsPatch) -> settings_mod.Settings:
    updated = settings_mod.save(get_store(), patch)
    llm.set_provider_name(updated.llm_provider)
    return updated


class Credentials(BaseModel):
    api_key: str | None = Field(default=None, max_length=500)
    provider: str | None = Field(default=None, max_length=32)


@app.put("/api/v1/credentials", dependencies=auth)
def put_credentials(body: Credentials) -> dict:
    llm.set_api_key((body.api_key or "").strip() or None)
    return {"ok": True}


@app.post("/api/v1/credentials/test", dependencies=auth)
async def test_credentials(body: Credentials) -> dict:
    try:
        key = (body.api_key or "").strip() or None
        await llm.make_provider(key, provider_name=body.provider).check()
        return {"ok": True}
    except LLMError as e:
        return {"ok": False, "code": e.code, "message": e.message}


# ---------- quick ask (Sprint 1, not tied to a session) ----------
class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    language: str | None = Field(default=None, max_length=10)
    role: str | None = Field(default=None, max_length=1000)


@app.post("/api/v1/ask", dependencies=auth)
async def ask(body: AskBody) -> StreamingResponse:
    s = settings_mod.load(get_store())
    req = AskRequest(question=body.question, language=body.language or s.language, role=body.role or s.role_prompt or None)

    async def gen():
        start = time.perf_counter()
        first: float | None = None
        try:
            provider = llm.get_provider()
            async for text in provider.stream(req):
                if first is None:
                    first = time.perf_counter()
                yield sse("delta", {"text": text})
            end = time.perf_counter()
            yield sse(
                "done",
                {
                    "latency_ms": round((end - start) * 1000),
                    "first_token_ms": round(((first or end) - start) * 1000),
                    "model": provider.model,
                },
            )
        except LLMError as e:
            yield sse("error", {"code": e.code, "message": e.message})
        except Exception as e:  # noqa: BLE001
            yield sse("error", {"code": "LLM_ERROR", "message": str(e)})
        # Client disconnect (Esc) cancels this generator and closes the provider stream (US-02-AC3).

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ---------- sessions (US-06, US-08, US-09, US-11) ----------
class NewSession(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    consent: bool = False


class SessionPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    end: bool = False


@app.post("/api/v1/sessions", dependencies=auth)
def create_session(body: NewSession) -> dict:
    if not body.consent:
        # US-11-AC1: a session cannot start before the user confirms participants were told.
        raise HTTPException(status_code=400, detail="CONSENT_REQUIRED")
    st = get_store()
    s = settings_mod.load(st)
    title = body.title or f"Cuộc họp {datetime.now().strftime('%d/%m %H:%M')}"
    return st.create_session(title, s.language)


@app.get("/api/v1/sessions", dependencies=auth)
def list_sessions(q: str | None = Query(default=None, max_length=200)) -> list[dict]:
    return get_store().list_sessions(q)


def _session_or_404(sid: str) -> dict:
    s = get_store().get_session_row(sid)
    if not s:
        raise HTTPException(status_code=404, detail="SESSION_NOT_FOUND")
    return s


@app.get("/api/v1/sessions/{sid}", dependencies=auth)
def get_session(sid: str) -> dict:
    s = _session_or_404(sid)
    st = get_store()
    return {**s, "segments": st.segments(sid), "qa": st.qa_items(sid), "summary": st.summary(sid)}


async def _summarize(sid: str) -> None:
    st = get_store()
    lines = [(g["speaker"], g["text"]) for g in st.segments(sid)]
    if not lines:
        st.update_session(sid, status="ended")
        return
    st.update_session(sid, status="summarizing")
    try:
        provider = llm.get_provider()
        result = await provider.summarize(lines)
        st.save_summary(sid, result.model_dump(), provider.model)
        st.update_session(sid, status="ended")
    except LLMError as e:
        st.update_session(sid, status="summary_failed")
        raise HTTPException(status_code=502, detail=f"{e.code}: {e.message}") from e


async def _summarize_quietly(sid: str) -> None:
    try:
        await _summarize(sid)
    except HTTPException:
        pass  # status already set to summary_failed; the history view offers a retry


@app.patch("/api/v1/sessions/{sid}", dependencies=auth)
async def patch_session(sid: str, body: SessionPatch, background: BackgroundTasks) -> dict:
    s = _session_or_404(sid)
    st = get_store()
    if body.title:
        st.update_session(sid, title=body.title)
    if body.end and not s["ended_at"]:
        st.update_session(sid, ended_at=time.time(), status="ended")
        background.add_task(_summarize_quietly, sid)
    return st.get_session_row(sid)  # type: ignore[return-value]


@app.post("/api/v1/sessions/{sid}/summary", dependencies=auth)
async def regenerate_summary(sid: str) -> dict:
    _session_or_404(sid)
    await _summarize(sid)
    return get_store().summary(sid) or {}


@app.delete("/api/v1/sessions/{sid}", dependencies=auth)
def delete_session(sid: str) -> dict:
    if not get_store().delete_session(sid):
        raise HTTPException(status_code=404, detail="SESSION_NOT_FOUND")
    return {"ok": True}


@app.put("/api/v1/qa/{qa_id}/pin", dependencies=auth)
def pin_qa(qa_id: str, pinned: bool = True) -> dict:
    get_store().set_pinned(qa_id, pinned)
    return {"ok": True}


def _ms(ms: int) -> str:
    s = ms // 1000
    return f"{s // 60:02d}:{s % 60:02d}"


@app.get("/api/v1/sessions/{sid}/export", dependencies=auth, response_class=PlainTextResponse)
def export_session(sid: str) -> str:
    d = get_session(sid)
    started = datetime.fromtimestamp(d["started_at"]).strftime("%d/%m/%Y %H:%M")
    out = [f"# {d['title']}", "", f"Bắt đầu: {started}", ""]
    if d["summary"]:
        sm = d["summary"]
        out += ["## Tóm tắt", "", sm["overview"], ""]
        out += [f"- {p}" for p in sm["key_points"]] + [""]
        if sm["action_items"]:
            out += ["## Việc cần làm", ""]
            out += [f"- [ ] {a['content']}" + (f" — {a['owner']}" if a.get("owner") else "") for a in sm["action_items"]]
            out.append("")
    if d["qa"]:
        out += ["## Hỏi đáp", ""]
        for q in d["qa"]:
            out += [f"**H:** {q['question']}", "", q["answer"], ""]
    out += ["## Transcript", ""]
    who = {"me": "Tôi", "them": "Họ"}
    out += [f"`{_ms(g['start_ms'])}` **{who[g['speaker']]}:** {g['text']}" for g in d["segments"]]
    return "\n".join(out) + "\n"


# ---------- live (US-03, US-04, US-05, US-07) ----------
@app.websocket("/ws/live")
async def live(ws: WebSocket, session_id: str, token: str) -> None:
    if not secrets.compare_digest(token, TOKEN):
        await ws.close(code=4401)
        return
    if not get_store().get_session_row(session_id):
        await ws.close(code=4404)
        return
    await ws.accept()
    await LiveSession(ws, get_store(), session_id).run()


def _parent_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes

        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _watch_parent() -> None:
    """Exit when the Electron app that spawned us is gone (e.g. it crashed or was force-killed)."""
    import threading
    import time

    pid = int(os.getenv("SUPERCHEAT_PARENT_PID", "0") or 0)
    if not pid:
        return

    def loop() -> None:
        while True:
            time.sleep(2)
            if not _parent_alive(pid):
                os._exit(0)

    threading.Thread(target=loop, daemon=True, name="parent-watch").start()


def run() -> None:
    import uvicorn

    _watch_parent()

    port = int(os.getenv("SUPERCHEAT_PORT", "8765"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", ws_max_size=8 * 1024 * 1024)


if __name__ == "__main__":
    run()
