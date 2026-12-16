# 002 — Plan kỹ thuật

| Phần | Vị trí | Việc |
|---|---|---|
| Capture | `renderer/src/audio.ts` | `getUserMedia` (mic) + `getDisplayMedia` (loopback + màn hình), ScriptProcessor → PCM16 16 kHz, khung 100 ms |
| Socket | `renderer/src/live.ts` | `WS /api/v1/ws/live?session_id&token`, tự kết nối lại; frame nhị phân `[kênh][PCM16]` |
| Segmenter | `sidecar/app/stt/segmenter.py` | VAD theo năng lượng, ngưỡng thích nghi, hangover 700 ms, tối đa 15 s / câu |
| STT | `sidecar/app/stt/engine.py` | faster-whisper `small` int8 CPU cho câu chốt, `base` cho chữ tạm; chạy nháp khi tải; chỉ nhận vi/en, lọc câu ảo giác; `SUPERCHEAT_STT=mock` cho test |
| Detector | `sidecar/app/qa/detector.py` | luật VI/EN, ngưỡng 0,5 |
| Live | `sidecar/app/live.py` | hàng đợi STT, phát `status`, `speech`, `transcript.final`, `question.detected`, `answer.start/delta/done/stopped`, `error` |

Sự kiện client → server (text): `ask`, `answer {segment_id}`, `stop_answer`, `screen {data}`, `settings_changed`.
Close code: `4401` sai token, `4404` không có phiên.

## Độ trễ (đo 16/12, CPU 16 luồng, TTS tiếng Anh phát thời gian thực)
| | Trước | Sau |
|---|---|---|
| Chữ đầu tiên hiện ra | chỉ khi hết câu | ~1 s sau khi bắt đầu nói |
| Câu chốt sau khi dừng nói | ~3,7 s | ~1,2–1,3 s (+0,5 s chờ im lặng) |
