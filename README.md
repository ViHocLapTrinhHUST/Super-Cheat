# SuperCheat – AI Meeting Copilot

Overlay desktop (Windows/macOS) nghe cuộc họp, chép lời và gợi ý câu trả lời bằng LLM.
Thiết kế đầy đủ: https://claude.ai/artifact/N68jzPSZ1P5VAUK1Aza5wa · Spec: [`specs/`](specs/)

```
apps/desktop   Electron + React + TypeScript (overlay, main process)
apps/sidecar   FastAPI trên 127.0.0.1 (LLM, STT faster-whisper, lịch sử SQLite mã hoá)
specs/         constitution + spec/plan/tasks cho từng tính năng (SDD)
```

## Chạy lần đầu

Cần Python 3.11+ và Node.js 20+.

```bash
# sidecar
cd apps/sidecar
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt     # macOS: .venv/bin/python
.venv\Scripts\python -m pytest -q

# desktop
cd ../desktop
npm install
npm run dev:mock      # không cần API key, trả lời giả lập
npm run dev           # dùng Claude
```

`npm run dev` dùng Claude qua SDK `anthropic`. Credential:

```bash
ant auth login        # hoặc đặt biến môi trường ANTHROPIC_API_KEY
```

Đổi model bằng `SUPERCHEAT_MODEL` (mặc định `claude-opus-5-5`, effort `low` để ưu tiên tốc độ).

## Tính năng

- **Họp:** chép lời micro (“Tôi”) và âm thanh loa (“Họ”) bằng Whisper chạy trên máy, tự nhận câu hỏi của người khác và stream gợi ý trả lời; hỏi tiếp trong ngữ cảnh; tuỳ chọn gửi ảnh màn hình làm ngữ cảnh.
- **Hỏi nhanh:** gõ câu hỏi, trả lời stream.
- **Lịch sử:** tóm tắt + việc cần làm sau mỗi buổi, tìm kiếm, xuất Markdown, xoá.
- **Cài đặt:** ngôn ngữ, vai trò, tự trả lời, phím tắt, độ đậm overlay, mô hình Whisper, API key (lưu bằng kho bảo mật OS), thời gian lưu dữ liệu.
- **Riêng tư:** phải xác nhận đã thông báo người tham gia; không lưu âm thanh; transcript mã hoá; overlay ẩn khỏi chia sẻ màn hình.

Bản cài có sẵn mô hình Whisper `small` (câu chốt) và `base` (chữ hiện trực tiếp khi đang nói), không cần tải thêm. Khi chạy dev, lần đầu sẽ tải về `apps/sidecar/models`. Đặt `SUPERCHEAT_DEBUG=1` để xem thời gian từng bước STT.

## Đóng gói bản cài (Windows)

```bash
cd apps/desktop
npm run build:sidecar   # PyInstaller -> apps/sidecar/dist/supercheat-sidecar + dist/models
npm run dist            # -> release/SuperCheat-Setup-0.1.0.exe
```

macOS: `npm run dist:mac` trên máy Mac (sidecar cũng phải build trên Mac). Bản cài chưa ký số nên Windows SmartScreen sẽ hỏi “Run anyway”.

## Phím tắt

| Phím | Việc |
|---|---|
| `Ctrl+Shift+Space` | Ẩn / hiện overlay (không lấy focus của app họp; đổi được trong Cài đặt) |
| `Enter` | Gửi câu hỏi (`Shift+Enter` xuống dòng) |
| `Esc` | Dừng câu trả lời đang chạy; nếu không có thì ẩn overlay |
| `Alt+↑` / `Alt+↓` | Xem câu hỏi trước / sau |

Overlay bật content protection nên **không hiện khi chia sẻ màn hình hay chụp màn hình** (Windows 10 2004+ / macOS).

## Quy ước

- Nhánh `feat/<task-wbs>-<ten>`; PR cần 1 review + test xanh.
- Test đặt tên theo AC: `test_US_02_AC1_...` (xem `specs/constitution.md`).
