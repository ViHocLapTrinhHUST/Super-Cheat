# 002 — Nghe cuộc họp, transcript trực tiếp, tự trả lời (Sprint 2, tuần 12–13)

**Mục tiêu sprint:** bật “Họp”, app chép lời hai phía và tự gợi ý trả lời khi người khác hỏi.
**Stories:** US-03, US-04, US-05, US-06 · **WBS:** 2.x

## US-03 — Bắt mic và âm thanh loa (Must, 5 SP)
- **AC1** Given đã đồng ý ghi âm, When bắt đầu phiên, Then app gửi 2 kênh PCM16 16 kHz: kênh 0 = micro (“Tôi”), kênh 1 = loopback loa (“Họ”).
- **AC2** Given không bắt được một nguồn, When bắt đầu, Then phiên vẫn chạy với nguồn còn lại và hiện cảnh báo; không nguồn nào → báo lỗi.

## US-04 — Transcript trực tiếp có nhãn Tôi / Họ (Must, 13 SP)
- **AC1** Given đang nghe, When một người nói xong một câu (im ≥ 0,7 s), Then dòng transcript có nhãn đúng kênh hiện trong overlay.
- **AC2** Given STT chạy trên máy (faster-whisper), When chạy, Then âm thanh không rời máy và không được lưu ra đĩa.
- **AC3** Đang nói → chữ tạm (mờ, nghiêng) hiện sau ~1 s và cập nhật mỗi ~1 s; câu chốt thay thế trong ~1,3 s sau khi người nói dừng.
- **AC4** Ngôn ngữ (vi/en) đoán ở câu đầu rồi khoá theo từng kênh để không tốn thêm một lượt Whisper mỗi câu.

## US-05 — Tự nhận câu hỏi của người khác và gợi ý trả lời < 3 s (Must, 8 SP)
- **AC1** Given kênh “Họ” vừa kết thúc một câu hỏi, When tự trả lời đang bật, Then thẻ gợi ý bắt đầu stream (đo `latency_ms` từ lúc câu kết thúc).
- **AC2** Câu trần thuật / câu của chính mình (“Tôi”) không tự kích hoạt; người dùng vẫn bấm “Trả lời” trên bất kỳ dòng nào được.
- **AC3** Bấm Esc / Dừng → ngừng sinh, giữ phần đã có.

## US-06 — Lưu phiên (Should, 3 SP)
- **AC1** Mỗi phiên lưu transcript + câu hỏi/đáp vào SQLite, nội dung mã hoá (Fernet).
