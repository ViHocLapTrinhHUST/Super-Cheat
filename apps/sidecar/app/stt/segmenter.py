"""Energy-based voice activity segmentation per channel.

Input: PCM16 mono 16 kHz in arbitrary-size chunks. Output: utterances (speech between
silences), cut after `hangover_ms` of silence or `max_ms` of continuous speech."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

SR = 16000
FRAME = 1600  # 100 ms


@dataclass
class Utterance:
    audio: np.ndarray  # int16
    start_ms: int
    end_ms: int


@dataclass
class Segmenter:
    hangover_ms: int = 500
    min_speech_ms: int = 400
    max_ms: int = 12000
    min_rms: float = 350.0
    ratio: float = 3.0
    preroll_frames: int = 2

    _buf: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int16))
    _frames_seen: int = 0
    _noise: float = 200.0
    _speech: list = field(default_factory=list)
    _preroll: list = field(default_factory=list)
    _silence: int = 0
    _voiced: int = 0
    _start_frame: int = 0
    speaking: bool = False

    def feed(self, pcm: bytes | np.ndarray) -> list[Utterance]:
        data = np.frombuffer(pcm, dtype=np.int16) if isinstance(pcm, (bytes, bytearray, memoryview)) else pcm
        self._buf = np.concatenate([self._buf, data])
        out: list[Utterance] = []
        while len(self._buf) >= FRAME:
            frame, self._buf = self._buf[:FRAME], self._buf[FRAME:]
            u = self._frame(frame)
            if u:
                out.append(u)
        return out

    def current(self) -> tuple[np.ndarray, int] | None:
        """In-progress speech (for live partial transcripts) and its start time in ms."""
        if not self.speaking or not self._speech:
            return None
        return np.concatenate(self._speech), max(0, self._start_frame) * 100

    def flush(self) -> list[Utterance]:
        u = self._close() if self.speaking else None
        return [u] if u else []

    def _is_speech(self, frame: np.ndarray) -> bool:
        rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
        speech = rms > max(self.min_rms, self._noise * self.ratio)
        if not speech:
            # Track background noise slowly so the threshold adapts to the room / meeting volume.
            self._noise = 0.95 * self._noise + 0.05 * rms
        return speech

    def _frame(self, frame: np.ndarray) -> Utterance | None:
        idx = self._frames_seen
        self._frames_seen += 1
        speech = self._is_speech(frame)
        if not self.speaking:
            self._preroll.append(frame)
            self._preroll = self._preroll[-self.preroll_frames :]
            if speech:
                self.speaking = True
                self._speech = list(self._preroll)
                self._start_frame = idx - (len(self._preroll) - 1)
                self._voiced, self._silence = 1, 0
            return None
        self._speech.append(frame)
        if speech:
            self._voiced += 1
            self._silence = 0
        else:
            self._silence += 1
        if self._silence * 100 >= self.hangover_ms or len(self._speech) * 100 >= self.max_ms:
            return self._close()
        return None

    def _close(self) -> Utterance | None:
        frames, voiced, start = self._speech, self._voiced, self._start_frame
        self.speaking = False
        self._speech, self._preroll, self._silence, self._voiced = [], [], 0, 0
        if voiced * 100 < self.min_speech_ms:
            return None
        # Trim trailing silence frames.
        trailing = 0
        audio = np.concatenate(frames)
        end_frame = start + len(frames) - trailing
        return Utterance(audio=audio, start_ms=max(0, start) * 100, end_ms=end_frame * 100)
