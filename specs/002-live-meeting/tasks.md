# 002 — Tasks

- [x] Capture 2 kênh + gửi PCM qua WebSocket
- [x] Segmenter VAD + test (`test_segmenter.py`)
- [x] faster-whisper on-device, model tải về `models/`
- [x] Detector câu hỏi VI/EN + test (`test_US_05_*`)
- [x] Pipeline live: tự trả lời chỉ cho kênh “Họ” (`test_US_05_live_pipeline_auto_answers_their_question_only`)
- [x] Lưu phiên mã hoá (`test_US_11_AC2_database_text_is_encrypted`)
- [x] UI LivePanel: transcript, chip đang nói, thẻ gợi ý, hỏi tiếp
- [x] E2E thủ công: TTS qua loa → Whisper → phát hiện câu hỏi → trả lời (16/12)
- [ ] AudioWorklet thay ScriptProcessor (deprecated, chưa ảnh hưởng)
- [ ] Loopback trên macOS (cần BlackHole / ScreenCaptureKit audio)
