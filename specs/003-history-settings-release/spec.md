# 003 — Ngữ cảnh màn hình, tóm tắt, lịch sử, cài đặt, bản cài (Sprint 3, tuần 14–15)

**Stories:** US-07, US-08, US-09, US-10, US-11, US-12, US-14

## US-07 — Dùng slide đang chiếu làm ngữ cảnh (Should, 5 SP)
- **AC1** Bật “ảnh màn hình” → mỗi 5 s chụp màn hình chính (JPEG ≤ 1280 px), câu trả lời gửi kèm ảnh nếu ảnh mới hơn 15 s.
- **AC2** Tắt → không chụp, không gửi.

## US-08 — Tóm tắt + việc cần làm khi kết thúc (Should, 5 SP)
- **AC1** Kết thúc phiên → sidecar tạo tóm tắt có cấu trúc (tóm tắt, ý chính, việc cần làm có người phụ trách), xem trong Lịch sử.
- **AC2** Có thể tạo lại tóm tắt và xuất Markdown.

## US-09 — Tìm kiếm lịch sử (Should, 3 SP)
- **AC1** Gõ từ khoá → danh sách phiên có tiêu đề/transcript/câu trả lời khớp. Xoá phiên → xoá hẳn (VACUUM).

## US-10 — Cài đặt ngôn ngữ, vai trò, phím tắt, API key (Must, 5 SP)
- **AC1** Đổi ngôn ngữ / vai trò → áp dụng cho câu trả lời tiếp theo, không cần khởi động lại.
- **AC2** Đổi phím tắt bằng cách bấm tổ hợp mới; nếu trùng app khác → báo lỗi và giữ phím cũ.
- **AC3** API key được kiểm tra trước khi lưu, lưu bằng kho bảo mật của OS (`safeStorage`), không bao giờ hiện lại đầy đủ.

## US-11 — Xin phép và mã hoá (Must, 3 SP)
- **AC1** Không tạo được phiên nếu chưa tick “đã thông báo cho người tham gia” (`400 CONSENT_REQUIRED`).
- **AC2** Văn bản trong DB được mã hoá; khoá DB nằm trong `safeStorage`. Không lưu âm thanh. Tự xoá phiên cũ hơn N ngày.

## US-12 — Cài bằng một file (Must, 3 SP)
- **AC1** `SuperCheat-Setup-<ver>.exe` (NSIS) cài được không cần Python/Node; sidecar đóng gói bằng PyInstaller.
- **AC2** macOS: `npm run dist:mac` tạo `.dmg` (phải build trên máy Mac).

## US-14 — Ghim, sao chép, tạo lại câu trả lời (Could)
- **AC1** Thẻ trả lời có Ghim / Sao chép / Tạo lại và chuyển qua lại giữa các câu trả lời.
