"""Live meeting pipeline over one WebSocket (tasks 2.4–2.9, 3.2).

client -> server
  binary  [1 byte channel: 0 = me (mic), 1 = them (system audio)] + PCM16 LE mono 16 kHz
  text    {"type": "ask", "text": str}            manual question
          {"type": "answer", "segment_id": str}   answer a transcript line on demand
          {"type": "stop_answer"}
          {"type": "screen", "data": base64 jpeg}  latest screenshot for screen context
          {"type": "settings_changed"}

server -> client
  status, speech, transcript.partial, transcript.final, question.detected,
  answer.start, answer.delta, answer.done, answer.stopped, error
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections import deque

from fastapi import WebSocket, WebSocketDisconnect

from . import settings as settings_mod
from .db import Store, new_id
from .qa.detector import THRESHOLD, question_score
from .qa.llm import AskRequest, LLMError, get_provider
from .stt.engine import engine_loaded, get_engine, get_partial_engine
from .stt.segmenter import Segmenter, Utterance

SCREEN_MAX_AGE_S = 15
CONTEXT_LINES = 12
PARTIAL_EVERY_S = 0.5  # how often to refresh the greyed-out "being spoken" line
PARTIAL_MIN_MS = 800  # don't bother with less audio than this
PARTIAL_GROWTH_MS = 400  # re-transcribe only when this much new speech arrived
LANG_LOCK_VOTES = 2  # after N agreeing detections a channel's language is fixed
LANG_SURE = 0.9  # ...or right away when one detection is this confident


import os
import sys

_DEBUG = os.getenv("SUPERCHEAT_DEBUG") == "1"
_T0 = time.perf_counter()


def dbg(*a) -> None:
    if _DEBUG:
        print(f"[live {time.perf_counter() - _T0:7.2f}]", *a, file=sys.stderr, flush=True)


class LangLock:
    """Detect vi/en on the first utterances of a channel, then stop paying for detection."""

    def __init__(self) -> None:
        self.votes: list[str] = []
        self.locked: str | None = None

    def guess(self) -> str | None:
        return self.locked or (self.votes[-1] if self.votes else None)

    def add(self, lang: str, conf: float = 0.0) -> None:
        if self.locked:
            return
        self.votes.append(lang)
        if conf >= LANG_SURE or self.votes[-LANG_LOCK_VOTES:].count(lang) == LANG_LOCK_VOTES:
            self.locked = lang


class LiveSession:
    def __init__(self, ws: WebSocket, store: Store, session_id: str):
        self.ws = ws
        self.store = store
        self.sid = session_id
        self.settings = settings_mod.load(store)
        self.seg = {"me": Segmenter(), "them": Segmenter()}
        self.queue: asyncio.Queue[tuple[str, Utterance, float, int] | None] = asyncio.Queue()
        self.recent: deque[tuple[str, str]] = deque(maxlen=CONTEXT_LINES)
        self.lines: dict[str, str] = {}
        self.answer_task: asyncio.Task | None = None
        self.screen: tuple[str, float] | None = None
        self._send_lock = asyncio.Lock()
        self._open = True
        self.langs = {"me": LangLock(), "them": LangLock()}
        self._busy = False  # a final transcription is running
        self._partial_len = {"me": 0, "them": 0}
        self._utt_no = {"me": 0, "them": 0}
        self.engine = None
        self.pengine = None  # faster model for partials
        for s in store.segments(session_id)[-CONTEXT_LINES:]:
            self.recent.append((s["speaker"], s["text"]))
            self.lines[s["id"]] = s["text"]

    async def send(self, event: dict) -> None:
        if not self._open:
            return
        async with self._send_lock:
            try:
                await self.ws.send_text(json.dumps(event, ensure_ascii=False))
            except Exception:  # noqa: BLE001 - socket gone; keep processing so data is saved
                self._open = False

    # ---------- main loop ----------
    async def run(self) -> None:
        worker = asyncio.create_task(self._stt_worker())
        partials = asyncio.create_task(self._partial_loop())
        try:
            while True:
                msg = await self.ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes"):
                    self._on_audio(msg["bytes"])
                elif msg.get("text"):
                    await self._on_text(json.loads(msg["text"]))
        except WebSocketDisconnect:
            pass
        finally:
            self._open = False
            partials.cancel()
            for speaker, s in self.seg.items():
                for u in s.flush():
                    self.queue.put_nowait((speaker, u, time.perf_counter(), self._utt_no[speaker]))
            self.queue.put_nowait(None)
            with contextlib.suppress(Exception):
                await asyncio.wait_for(worker, timeout=60)
            if self.answer_task:
                self.answer_task.cancel()

    def _on_audio(self, data: bytes) -> None:
        if len(data) < 3:
            return
        speaker = "me" if data[0] == 0 else "them"
        seg = self.seg[speaker]
        was = seg.speaking
        for u in seg.feed(data[1:]):
            dbg(f"utterance closed {speaker}#{self._utt_no[speaker]} {u.start_ms}-{u.end_ms}ms")
            self._partial_len[speaker] = 0
            self.queue.put_nowait((speaker, u, time.perf_counter(), self._utt_no[speaker]))
            self._utt_no[speaker] += 1
        if seg.speaking != was:
            asyncio.create_task(self.send({"type": "speech", "speaker": speaker, "active": seg.speaking}))

    async def _on_text(self, m: dict) -> None:
        t = m.get("type")
        if t == "ask" and m.get("text", "").strip():
            self.start_answer(m["text"].strip(), None, "manual", None)
        elif t == "answer" and m.get("segment_id") in self.lines:
            self.start_answer(self.lines[m["segment_id"]], m["segment_id"], "manual", None)
        elif t == "stop_answer" and self.answer_task:
            self.answer_task.cancel()
        elif t == "screen" and isinstance(m.get("data"), str):
            self.screen = (m["data"], time.time())
        elif t == "settings_changed":
            self.settings = settings_mod.load(self.store)
            self.langs = {"me": LangLock(), "them": LangLock()}

    def _language(self, speaker: str) -> str | None:
        return None if self.settings.language == "auto" else self.settings.language

    def _lang_hint(self, speaker: str) -> str | None:
        """Language to force for this channel, or None to let Whisper detect it (same pass)."""
        return self._language(speaker) or self.langs[speaker].locked

    # ---------- speech to text ----------
    async def _stt_worker(self) -> None:
        size = self.settings.whisper_model
        try:
            if not engine_loaded(size):
                await self.send({"type": "status", "stt": "loading", "model": size})
            engine = await asyncio.to_thread(get_engine, size)
            self.engine = engine
            asyncio.create_task(self._load_partial_engine(size))
            await self.send({"type": "status", "stt": "ready", "engine": engine.name})
        except Exception as e:  # noqa: BLE001
            await self.send({"type": "error", "code": "STT_UNAVAILABLE", "message": f"Không tải được mô hình nhận dạng giọng nói: {e}"})
            return
        while True:
            item = await self.queue.get()
            if item is None:
                return
            speaker, utt, closed_at, utt_no = item
            self._busy = True
            try:
                hint = self._lang_hint(speaker)
                t = time.perf_counter()
                dbg(f"final {speaker}#{utt_no} start, waited {t - closed_at:.2f}s, {len(utt.audio) / 16000:.1f}s audio, lang={hint}")
                text, lang, conf = await asyncio.to_thread(engine.transcribe, utt.audio, hint)
                if hint is None and text:
                    self.langs[speaker].add(lang, conf)
                dbg(f"final {speaker}#{utt_no} done {time.perf_counter() - t:.2f}s {lang} {conf:.2f} {text!r}")
            except Exception as e:  # noqa: BLE001
                await self.send({"type": "error", "code": "STT_ERROR", "message": str(e)})
                continue
            finally:
                self._busy = False
            if not text:
                await self.send({"type": "transcript.partial", "speaker": speaker, "text": ""})
                continue
            score = question_score(text)
            seg = self.store.add_segment(self.sid, speaker, text, utt.start_ms, utt.end_ms, score)
            self.recent.append((speaker, text))
            self.lines[seg["id"]] = text
            await self.send({"type": "transcript.final", **seg, "stt_ms": round((time.perf_counter() - closed_at) * 1000)})
            # Only the other side's questions are answered automatically (US-05-AC2).
            if speaker == "them" and score >= THRESHOLD:
                await self.send({"type": "question.detected", "segment_id": seg["id"], "score": round(score, 2)})
                if self.settings.auto_answer:
                    self.start_answer(text, seg["id"], "auto", closed_at)

    async def _load_partial_engine(self, size: str) -> None:
        try:
            self.pengine = await asyncio.to_thread(get_partial_engine, size)
        except Exception:  # noqa: BLE001 - no partials, finals still work
            self.pengine = self.engine

    async def _partial_loop(self) -> None:
        """While someone is talking, keep a rough transcript of the current sentence on screen."""
        while True:
            await asyncio.sleep(PARTIAL_EVERY_S)
            eng = self.pengine
            if eng is None or not self.queue.empty():
                continue  # finals first: they matter more than a preview
            if eng is self.engine and self._busy:
                continue  # same model as finals: don't make the final wait
            best = None
            for speaker, seg in self.seg.items():
                cur = seg.current()
                if cur is None:
                    continue
                audio, _start = cur
                ms = len(audio) * 1000 // 16000
                if ms >= PARTIAL_MIN_MS and ms - self._partial_len[speaker] >= PARTIAL_GROWTH_MS:
                    if best is None or ms - self._partial_len[speaker] > best[2]:
                        best = (speaker, audio, ms - self._partial_len[speaker], ms)
            if best is None:
                continue
            speaker, audio, _grow, ms = best
            n = self._utt_no[speaker]
            try:
                hint = self._lang_hint(speaker) or self.langs[speaker].guess()
                t = time.perf_counter()
                text, lang, conf = await asyncio.to_thread(eng.partial, audio, hint)
                if hint is None and text and conf >= LANG_SURE:
                    # The fast model is sure enough: finals skip their (slow) detection pass.
                    self.langs[speaker].add(lang, conf)
                dbg(f"partial {speaker}#{n} {ms}ms took {time.perf_counter() - t:.2f}s {text!r}")
            except Exception:  # noqa: BLE001 - previews are best effort
                continue
            if n == self._utt_no[speaker] and self._partial_len[speaker] < ms:
                self._partial_len[speaker] = ms
                if text:
                    await self.send({"type": "transcript.partial", "speaker": speaker, "text": text})

    # ---------- answers ----------
    def start_answer(self, question: str, segment_id: str | None, source: str, t0: float | None) -> None:
        if self.answer_task and not self.answer_task.done():
            self.answer_task.cancel()
        self.answer_task = asyncio.create_task(self._answer(question, segment_id, source, t0 or time.perf_counter()))

    async def _answer(self, question: str, segment_id: str | None, source: str, t0: float) -> None:
        qa_id = new_id("qa")
        s = self.settings
        shot = None
        if s.screen_context and self.screen and time.time() - self.screen[1] <= SCREEN_MAX_AGE_S:
            shot = self.screen[0]
        req = AskRequest(
            question=question,
            language=s.language,
            role=s.role_prompt or None,
            transcript=list(self.recent),
            screenshot_jpeg_b64=shot,
        )
        await self.send({"type": "answer.start", "qa_id": qa_id, "question": question, "source": source, "segment_id": segment_id, "used_screen": bool(shot)})
        text, first = "", None
        provider = None
        try:
            provider = get_provider()
            async for chunk in provider.stream(req):
                if first is None:
                    first = time.perf_counter()
                text += chunk
                await self.send({"type": "answer.delta", "qa_id": qa_id, "text": chunk})
            end = time.perf_counter()
            meta = {
                "latency_ms": round((end - t0) * 1000),
                "first_token_ms": round(((first or end) - t0) * 1000),
                "model": provider.model,
            }
            self.store.add_qa(self.sid, segment_id, question, text, source, provider.model, meta["latency_ms"], meta["first_token_ms"], bool(shot), qa_id)
            await self.send({"type": "answer.done", "qa_id": qa_id, "used_screen": bool(shot), **meta})
        except asyncio.CancelledError:
            if text:
                self.store.add_qa(self.sid, segment_id, question, text + " …", source, getattr(provider, "model", None), None, None, bool(shot), qa_id)
            await self.send({"type": "answer.stopped", "qa_id": qa_id})
            raise
        except LLMError as e:
            await self.send({"type": "error", "qa_id": qa_id, "code": e.code, "message": e.message})
