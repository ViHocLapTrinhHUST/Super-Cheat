# 003 — Plan kỹ thuật

- **Tóm tắt:** `messages.parse(output_format=MeetingSummary)` effort `medium`, chạy nền khi `PATCH /sessions/{id} {end:true}`; `POST /sessions/{id}/summary` để tạo lại; `GET /sessions/{id}/export` trả Markdown.
- **Lịch sử:** `GET /sessions?q=` giải mã rồi lọc (dữ liệu nhỏ, cục bộ); `DELETE` + `VACUUM`; `PUT /qa/{id}/pin`.
- **Cài đặt:** `GET/PUT /settings` (pydantic); phím tắt lưu ở main process (`userData/prefs.json`, IPC `hotkey:get/set`); API key: IPC `apikey:set` → `safeStorage` + `PUT /credentials`; `POST /credentials/test` gọi `models.retrieve` (không tốn token).
- **Cửa sổ quản lý:** `#manager/history|settings`, 1040×720.
- **Đóng gói:** `apps/sidecar/build_sidecar.ps1` (PyInstaller one-folder) → `electron-builder` copy vào `resources/sidecar`. Bản cài dùng `%APPDATA%/SuperCheat`, mô hình Whisper tải về `%APPDATA%/SuperCheat/models` ở lần họp đầu. Sidecar tự thoát khi app chết (`SUPERCHEAT_PARENT_PID`). Có icon khay để mở lại / thoát.
