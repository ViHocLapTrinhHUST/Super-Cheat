"""SQLite storage. Text columns are encrypted with Fernet (AES-128-CBC + HMAC) so the
database file is unreadable without the key the main process keeps in the OS keychain
(US-11-AC2, NFR-05)."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .config import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  language TEXT,
  started_at REAL NOT NULL,
  ended_at REAL,
  consent_at REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'live'
);
CREATE TABLE IF NOT EXISTS segments (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  speaker TEXT NOT NULL CHECK (speaker IN ('me','them')),
  text_enc BLOB NOT NULL,
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  is_question INTEGER NOT NULL DEFAULT 0,
  question_score REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_segments_session ON segments(session_id, start_ms);
CREATE TABLE IF NOT EXISTS qa_items (
  id TEXT PRIMARY KEY,
  session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
  segment_id TEXT,
  question_enc BLOB NOT NULL,
  answer_enc BLOB NOT NULL,
  source TEXT NOT NULL CHECK (source IN ('auto','manual')),
  model TEXT,
  latency_ms INTEGER,
  first_token_ms INTEGER,
  used_screen INTEGER NOT NULL DEFAULT 0,
  pinned INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_qa_session ON qa_items(session_id, created_at);
CREATE TABLE IF NOT EXISTS summaries (
  session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
  data_enc BLOB NOT NULL,
  model TEXT,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class Store:
    def __init__(self, path: Path | None = None, key: bytes | None = None):
        self.path = path or data_dir() / "supercheat.db"
        self._fernet = Fernet(key or self._load_key())
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(SCHEMA)

    # ---------- crypto ----------
    def _load_key(self) -> bytes:
        env = os.getenv("SUPERCHEAT_DB_KEY")
        if env:
            return env.encode()
        # Dev fallback when started without Electron: keep a key file next to the DB.
        kf = self.path.parent / "db.key"
        if not kf.exists():
            kf.write_bytes(Fernet.generate_key())
        return kf.read_bytes().strip()

    def enc(self, s: str) -> bytes:
        return self._fernet.encrypt(s.encode("utf-8"))

    def dec(self, b: bytes) -> str:
        try:
            return self._fernet.decrypt(b).decode("utf-8")
        except InvalidToken:
            return "[không giải mã được]"

    # ---------- helpers ----------
    def q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def x(self, sql: str, args: tuple = ()) -> None:
        with self._lock:
            self._db.execute(sql, args)

    # ---------- settings ----------
    def get_settings(self) -> dict[str, Any]:
        return {r["key"]: json.loads(r["value"]) for r in self.q("SELECT key, value FROM settings")}

    def put_settings(self, values: dict[str, Any]) -> None:
        with self._lock:
            for k, v in values.items():
                self._db.execute(
                    "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (k, json.dumps(v, ensure_ascii=False)),
                )

    # ---------- sessions ----------
    def create_session(self, title: str, language: str | None) -> dict:
        sid, now = new_id("ses"), time.time()
        self.x(
            "INSERT INTO sessions(id, title, language, started_at, consent_at, status) VALUES(?,?,?,?,?, 'live')",
            (sid, title, language, now, now),
        )
        return self.get_session_row(sid)  # type: ignore[return-value]

    def get_session_row(self, sid: str) -> dict | None:
        r = self.q("SELECT * FROM sessions WHERE id = ?", (sid,))
        return dict(r[0]) if r else None

    def update_session(self, sid: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        self.x(f"UPDATE sessions SET {cols} WHERE id = ?", (*fields.values(), sid))

    def close_dangling(self) -> list[str]:
        """Sessions left 'live' because the app crashed/was killed: end them at their last utterance."""
        ids = []
        for r in self.q("SELECT id, started_at FROM sessions WHERE ended_at IS NULL"):
            last = self.q("SELECT MAX(end_ms) AS m FROM segments WHERE session_id = ?", (r["id"],))[0]["m"] or 0
            self.update_session(r["id"], ended_at=r["started_at"] + last / 1000, status="ended")
            ids.append(r["id"])
        self.x("UPDATE sessions SET status = 'summary_failed' WHERE status = 'summarizing'")
        return ids

    def delete_session(self, sid: str) -> bool:
        with self._lock:
            n = self._db.execute("DELETE FROM sessions WHERE id = ?", (sid,)).rowcount
        if n:
            self.x("VACUUM")
        return bool(n)

    def list_sessions(self, query: str | None = None) -> list[dict]:
        rows = self.q(
            """SELECT s.*,
                 (SELECT COUNT(*) FROM qa_items q WHERE q.session_id = s.id) AS qa_count,
                 (SELECT COUNT(*) FROM segments g WHERE g.session_id = s.id) AS segment_count,
                 (SELECT COUNT(*) FROM summaries m WHERE m.session_id = s.id) AS has_summary
               FROM sessions s ORDER BY started_at DESC"""
        )
        out = [dict(r) for r in rows]
        if not query:
            return out
        ql = query.lower()
        hits = []
        for s in out:
            snippets = []
            if ql in s["title"].lower():
                snippets.append(s["title"])
            for g in self.q("SELECT text_enc, start_ms FROM segments WHERE session_id = ?", (s["id"],)):
                t = self.dec(g["text_enc"])
                if ql in t.lower():
                    snippets.append(t)
            for a in self.q("SELECT question_enc FROM qa_items WHERE session_id = ?", (s["id"],)):
                t = self.dec(a["question_enc"])
                if ql in t.lower():
                    snippets.append(t)
            if snippets:
                hits.append({**s, "matches": snippets[:3]})
        return hits

    def purge_older_than(self, days: int) -> int:
        cutoff = time.time() - days * 86400
        with self._lock:
            n = self._db.execute("DELETE FROM sessions WHERE started_at < ?", (cutoff,)).rowcount
        return n

    # ---------- segments ----------
    def add_segment(self, session_id: str, speaker: str, text: str, start_ms: int, end_ms: int, score: float) -> dict:
        gid = new_id("seg")
        self.x(
            "INSERT INTO segments VALUES(?,?,?,?,?,?,?,?)",
            (gid, session_id, speaker, self.enc(text), start_ms, end_ms, int(score >= 0.5), score),
        )
        return {
            "id": gid,
            "session_id": session_id,
            "speaker": speaker,
            "text": text,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "is_question": score >= 0.5,
            "question_score": round(score, 2),
        }

    def segments(self, session_id: str) -> list[dict]:
        rows = self.q("SELECT * FROM segments WHERE session_id = ? ORDER BY start_ms", (session_id,))
        return [
            {
                "id": r["id"],
                "speaker": r["speaker"],
                "text": self.dec(r["text_enc"]),
                "start_ms": r["start_ms"],
                "end_ms": r["end_ms"],
                "is_question": bool(r["is_question"]),
            }
            for r in rows
        ]

    # ---------- QA ----------
    def add_qa(
        self,
        session_id: str | None,
        segment_id: str | None,
        question: str,
        answer: str,
        source: str,
        model: str | None,
        latency_ms: int | None,
        first_token_ms: int | None,
        used_screen: bool,
        qa_id: str | None = None,
    ) -> str:
        qid = qa_id or new_id("qa")
        self.x(
            "INSERT INTO qa_items VALUES(?,?,?,?,?,?,?,?,?,?,0,?)",
            (
                qid,
                session_id,
                segment_id,
                self.enc(question),
                self.enc(answer),
                source,
                model,
                latency_ms,
                first_token_ms,
                int(used_screen),
                time.time(),
            ),
        )
        return qid

    def qa_items(self, session_id: str) -> list[dict]:
        rows = self.q("SELECT * FROM qa_items WHERE session_id = ? ORDER BY created_at", (session_id,))
        return [
            {
                "id": r["id"],
                "segment_id": r["segment_id"],
                "question": self.dec(r["question_enc"]),
                "answer": self.dec(r["answer_enc"]),
                "source": r["source"],
                "model": r["model"],
                "latency_ms": r["latency_ms"],
                "first_token_ms": r["first_token_ms"],
                "used_screen": bool(r["used_screen"]),
                "pinned": bool(r["pinned"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def set_pinned(self, qa_id: str, pinned: bool) -> None:
        self.x("UPDATE qa_items SET pinned = ? WHERE id = ?", (int(pinned), qa_id))

    # ---------- summary ----------
    def save_summary(self, session_id: str, data: dict, model: str) -> None:
        self.x(
            "INSERT INTO summaries VALUES(?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET data_enc = excluded.data_enc, model = excluded.model, created_at = excluded.created_at",
            (session_id, self.enc(json.dumps(data, ensure_ascii=False)), model, time.time()),
        )

    def summary(self, session_id: str) -> dict | None:
        r = self.q("SELECT * FROM summaries WHERE session_id = ?", (session_id,))
        if not r:
            return None
        try:
            data = json.loads(self.dec(r[0]["data_enc"]))
        except json.JSONDecodeError:
            return None
        return {**data, "model": r[0]["model"], "created_at": r[0]["created_at"]}
