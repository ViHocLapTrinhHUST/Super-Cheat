import json
import sqlite3
import time

import numpy as np
from fastapi.testclient import TestClient

from app.main import app, get_store
from tests.test_segmenter import silence, tone

client = TestClient(app)
AUTH = {"Authorization": "Bearer test-token"}


def new_session():
    r = client.post("/api/v1/sessions", json={"consent": True, "title": "Test"}, headers=AUTH)
    assert r.status_code == 200
    return r.json()["id"]


def test_US_11_AC1_consent_required():
    r = client.post("/api/v1/sessions", json={"consent": False}, headers=AUTH)
    assert r.status_code == 400 and r.json()["detail"] == "CONSENT_REQUIRED"


def test_US_11_AC2_database_text_is_encrypted():
    st = get_store()
    sid = new_session()
    st.add_segment(sid, "them", "bí mật kinh doanh rất riêng tư", 0, 1000, 0.0)
    raw = sqlite3.connect(st.path).execute("SELECT text_enc FROM segments WHERE session_id = ?", (sid,)).fetchone()[0]
    assert b"kinh doanh" not in raw and "bí mật".encode() not in raw
    assert st.segments(sid)[0]["text"] == "bí mật kinh doanh rất riêng tư"


def test_settings_roundtrip():
    r = client.put("/api/v1/settings", json={"role_prompt": "Backend intern", "language": "vi"}, headers=AUTH)
    assert r.json()["role_prompt"] == "Backend intern"
    assert client.get("/api/v1/settings", headers=AUTH).json()["language"] == "vi"
    assert client.put("/api/v1/settings", json={"opacity": 2}, headers=AUTH).status_code == 422


def frame(channel, pcm):
    return bytes([channel]) + pcm.tobytes()


def test_US_05_live_pipeline_auto_answers_their_question_only():
    from app.stt import engine as stt_engine

    stt_engine._engine = None  # restart the scripted mock STT from its first line
    client.put("/api/v1/settings", json={"auto_answer": True}, headers=AUTH)
    sid = new_session()
    events = []
    with client.websocket_connect(f"/ws/live?session_id={sid}&token=test-token") as ws:
        # Mock STT returns: greeting, intro question, cache question (in that order).
        speech = np.concatenate([silence(300), tone(1200), silence(1000)])
        ws.send_bytes(frame(1, speech))  # them: greeting -> not a question
        ws.send_bytes(frame(0, speech))  # me: "giới thiệu ... được không?" -> question but mine: no answer
        ws.send_bytes(frame(1, speech))  # them: cache question -> auto answer
        deadline = time.time() + 15
        while time.time() < deadline:
            ev = json.loads(ws.receive_text())
            events.append(ev)
            if ev["type"] == "answer.done":
                break
    kinds = [e["type"] for e in events]
    finals = [e for e in events if e["type"] == "transcript.final"]
    assert [f["speaker"] for f in finals] == ["them", "me", "them"]
    detected = [e for e in events if e["type"] == "question.detected"]
    assert len(detected) == 1 and detected[0]["segment_id"] == finals[2]["id"]
    starts = [e for e in events if e["type"] == "answer.start"]
    assert len(starts) == 1 and starts[0]["source"] == "auto"
    assert "answer.delta" in kinds and kinds[-1] == "answer.done"
    assert events[-1]["first_token_ms"] < 3000  # NFR-01 budget with mock STT/LLM

    detail = client.get(f"/api/v1/sessions/{sid}", headers=AUTH).json()
    assert len(detail["segments"]) == 3
    assert len(detail["qa"]) == 1 and detail["qa"][0]["source"] == "auto"


def test_US_08_end_session_generates_summary_and_export():
    st = get_store()
    sid = new_session()
    st.add_segment(sid, "them", "Mình chốt deadline thứ sáu nhé", 0, 1000, 0.0)
    st.add_segment(sid, "me", "Ok em sẽ gửi báo cáo", 1000, 2000, 0.0)
    r = client.patch(f"/api/v1/sessions/{sid}", json={"end": True}, headers=AUTH)
    assert r.status_code == 200
    for _ in range(50):
        d = client.get(f"/api/v1/sessions/{sid}", headers=AUTH).json()
        if d["summary"]:
            break
        time.sleep(0.05)
    assert d["summary"]["action_items"][0]["content"]
    md = client.get(f"/api/v1/sessions/{sid}/export", headers=AUTH).text
    assert "## Tóm tắt" in md and "**Họ:** Mình chốt deadline" in md


def test_US_09_search_and_delete():
    st = get_store()
    sid = new_session()
    st.add_segment(sid, "them", "Chúng ta dùng Kubernetes cho staging", 0, 1000, 0.0)
    hits = client.get("/api/v1/sessions", params={"q": "kubernetes"}, headers=AUTH).json()
    assert [h["id"] for h in hits] == [sid]
    assert client.delete(f"/api/v1/sessions/{sid}", headers=AUTH).json() == {"ok": True}
    assert client.get(f"/api/v1/sessions/{sid}", headers=AUTH).status_code == 404


def test_ws_rejects_bad_token():
    sid = new_session()
    try:
        with client.websocket_connect(f"/ws/live?session_id={sid}&token=nope") as ws:
            ws.receive_text()
        raise AssertionError("should have been rejected")
    except Exception as e:  # noqa: BLE001
        assert "4401" in str(e) or "WebSocketDisconnect" in type(e).__name__


def test_US_06_dangling_live_session_is_closed_on_startup(tmp_path):
    from app.db import Store

    from cryptography.fernet import Fernet

    st = Store(tmp_path / "x.db", key=Fernet.generate_key())
    s = st.create_session("Crash", None)
    st.add_segment(s["id"], "them", "hello there everyone", 0, 4000, 0.0)
    assert st.close_dangling() == [s["id"]]
    row = st.get_session_row(s["id"])
    assert row["status"] == "ended" and abs(row["ended_at"] - (row["started_at"] + 4)) < 0.01
    assert st.close_dangling() == []
