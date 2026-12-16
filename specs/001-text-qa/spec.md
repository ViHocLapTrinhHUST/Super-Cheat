# 001 — Overlay + hỏi đáp bằng chữ (Sprint 1, tuần 10–11)

**Mục tiêu sprint:** người dùng gõ câu hỏi trong overlay và nhận câu trả lời AI dạng stream.
**Stories:** US-01, US-02, US-13 · **WBS:** 1.3, 1.5, 1.6, 1.7, 1.9, 1.10

## US-01 — Bật/tắt overlay bằng phím tắt (Must, 5 SP)
Là người dùng, tôi muốn bật/tắt overlay luôn nằm trên cùng bằng phím tắt để xem gợi ý mà không rời app họp.

- **AC1** Given app đang chạy, When bấm `Ctrl+Shift+Space`, Then overlay hiện/ẩn trong < 150 ms.
- **AC2** Given app họp đang toàn màn hình, When overlay hiện, Then overlay vẫn nằm trên và không lấy focus bàn phím cho tới khi người dùng bấm vào nó.
- **AC3** Given người dùng kéo/đổi cỡ overlay, When mở lại app, Then vị trí và kích thước được giữ nguyên.

## US-02 — Hỏi bằng chữ, trả lời stream (Must, 8 SP)
Là người dùng, tôi muốn gõ câu hỏi và nhận câu trả lời AI dạng stream để kiểm tra kiến thức nhanh.

- **AC1** Given đã có credential hợp lệ, When gửi câu hỏi, Then token đầu tiên hiện trong < 2 s.
- **AC2** Given credential sai/thiếu, When gửi câu hỏi, Then hiện lỗi `KEY_INVALID` / `KEY_MISSING` thay vì treo.
- **AC3** Given câu trả lời đang stream, When bấm `Esc`, Then việc sinh dừng lại và phần đã nhận được giữ nguyên.

## US-13 — Ẩn overlay khỏi chia sẻ màn hình (Could)
- **AC1** Given OS hỗ trợ content protection và tuỳ chọn đang bật, When chia sẻ toàn màn hình, Then người xem không thấy overlay.
- **AC2** Given OS không hỗ trợ, When bật tuỳ chọn, Then hiện cảnh báo overlay có thể bị nhìn thấy.

## Ngoài phạm vi sprint này
Audio, transcript, lịch sử, cài đặt (API key nhập qua UI là Sprint 3 — Sprint 1 đọc credential từ môi trường).
