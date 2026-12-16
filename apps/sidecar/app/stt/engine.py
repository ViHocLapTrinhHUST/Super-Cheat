"""Speech-to-text adapters. Default: faster-whisper running locally (no key, no audio leaves
the machine). `SUPERCHEAT_STT=mock` gives a deterministic engine for tests."""

from __future__ import annotations

import os
import re
import threading
from typing import Protocol

import numpy as np

from ..config import models_dir

# Phrases Whisper tends to hallucinate on silence/music, especially in Vietnamese.
HALLUCINATIONS = re.compile(
    r"(subscribe|đăng ký kênh|like và share|cảm ơn các bạn đã (theo dõi|xem)|hẹn gặp lại các bạn|"
    r"ghiền mì gõ|thanks for watching|thank you for watching|amara\.org|vietsub|phụ đề)",
    re.IGNORECASE,
)
# Meetings are Vietnamese or English, so any CJK / Georgian / Cyrillic / etc. output is noise.
FOREIGN_SCRIPT = re.compile(r"[Ѐ-ӿ֐-ۿऀ-෿Ⴀ-ჿ぀-ヿ㐀-鿿가-힯]")
SUPPORTED = ("vi", "en")


def clean_text(text: str) -> str:
    """Drop known Whisper hallucinations and text in scripts we never expect."""
    text = text.strip()
    if not text or HALLUCINATIONS.search(text):
        return ""
    letters = [c for c in text if c.isalpha()]
    if letters and sum(1 for c in letters if FOREIGN_SCRIPT.match(c)) / len(letters) > 0.2:
        return ""
    return text


class STTEngine(Protocol):
    name: str

    def transcribe(self, audio: np.ndarray, language: str | None) -> tuple[str, str, float]:
        """-> (text, language used, confidence of that language among vi/en)."""
        ...

    def partial(self, audio: np.ndarray, language: str | None) -> tuple[str, str, float]: ...


def _bundled(size: str) -> str | None:
    """Model folder shipped with the installer (no first-run download), if there is one."""
    root = os.getenv("SUPERCHEAT_BUNDLED_MODELS")
    if root:
        d = os.path.join(root, f"faster-whisper-{size}")
        if os.path.isfile(os.path.join(d, "model.bin")):
            return d
    return None


def pick_vi_en(probs: list[tuple[str, float]]) -> tuple[str, float]:
    p = dict(probs or [])
    vi, en = p.get("vi", 0.0), p.get("en", 0.0)
    total = (vi + en) or 1.0
    return ("vi", vi / total) if vi > en else ("en", en / total)


class WhisperEngine:
    def __init__(self, size: str = "small", threads: int | None = None):
        from faster_whisper import WhisperModel

        self.name = f"whisper-{size}"
        threads = threads or max(2, (os.cpu_count() or 4) // 2)
        self._model = WhisperModel(
            _bundled(size) or size, device="cpu", compute_type="int8", cpu_threads=threads, download_root=str(models_dir())
        )
        self._lock = threading.Lock()
        # The first inference is several times slower (kernel init); pay it now, not on the first sentence.
        warm = (np.random.default_rng(0).standard_normal(16000) * 300).astype(np.int16)
        self.transcribe(warm, "en")

    def partial(self, audio: np.ndarray, language: str | None) -> tuple[str, str, float]:
        return self.transcribe(audio, language)

    def _run(self, f32: np.ndarray, language: str | None):
        segments, info = self._model.transcribe(
            f32,
            language=language,
            beam_size=1,
            vad_filter=False,
            condition_on_previous_text=False,
            without_timestamps=True,
        )
        parts = [s.text.strip() for s in segments if not (s.no_speech_prob > 0.6 or s.avg_logprob < -1.0)]
        return " ".join(p for p in parts if p), info

    def transcribe(self, audio: np.ndarray, language: str | None) -> tuple[str, str, float]:
        """One encoder pass: when the language is unknown Whisper detects it from the same pass."""
        f32 = audio.astype(np.float32) / 32768.0
        with self._lock:
            if language in SUPPORTED:
                text, _ = self._run(f32, language)
                return clean_text(text), language, 1.0
            text, info = self._run(f32, None)
            lang, conf = pick_vi_en(info.all_language_probs)
            if info.language != lang:
                # Detected something other than vi/en: redo with the likelier of the two.
                text, _ = self._run(f32, lang)
        return clean_text(text), lang, conf


class MockEngine:
    """Returns scripted lines in order; used by tests and `npm run dev:mock`."""

    name = "mock-stt"
    script = [
        "Chào em, mình bắt đầu buổi phỏng vấn nhé.",
        "Em hãy giới thiệu ngắn về bản thân được không?",
        "Vậy em sẽ thiết kế cache cho API đặt hàng như thế nào?",
    ]

    def __init__(self):
        self._i = 0

    def partial(self, audio: np.ndarray, language: str | None) -> tuple[str, str, float]:
        return "…", "vi", 1.0

    def transcribe(self, audio: np.ndarray, language: str | None) -> tuple[str, str, float]:
        line = self.script[self._i % len(self.script)]
        self._i += 1
        return line, "vi", 1.0


# Partials (the greyed-out line while someone talks) use a faster model than finals.
PARTIAL_MODEL = {"small": "base", "medium": "base"}

_engines: dict[str, STTEngine] = {}
_engine_lock = threading.Lock()


def _kind() -> str:
    return os.getenv("SUPERCHEAT_STT", "whisper").lower()


def get_engine(size: str) -> STTEngine:
    """Load (once) the engine for a model size. Blocking: call from a thread."""
    key = f"{_kind()}:{size}"
    with _engine_lock:
        if key not in _engines:
            _engines[key] = MockEngine() if _kind() == "mock" else WhisperEngine(size)
        return _engines[key]


def get_partial_engine(size: str) -> STTEngine:
    return get_engine(PARTIAL_MODEL.get(size, size))


def engine_loaded(size: str) -> bool:
    return f"{_kind()}:{size}" in _engines
