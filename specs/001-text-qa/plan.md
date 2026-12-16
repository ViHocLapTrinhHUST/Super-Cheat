# 001 — Plan kỹ thuật

## Thành phần
| Phần | Vị trí | Việc |
|---|---|---|
| Main process | `apps/desktop/src/main/` | Cửa sổ overlay trong suốt, always-on-top (`screen-saver` level), `globalShortcut`, `setContentProtection`, lưu bounds vào `userData/window-state.json`, khởi động & giám sát sidecar |
| Preload | `apps/desktop/src/preload/` | `contextBridge` lộ `window.supercheat.sidecar()` → `{ baseUrl, token }`, `hide()` |
| Renderer | `apps/desktop/src/renderer/` | Ô hỏi, thẻ trả lời stream, Esc để dừng, ↑/↓ xem câu trước |
| Sidecar | `apps/sidecar/app/` | FastAPI: `GET /api/v1/health`, `POST /api/v1/ask` (SSE) |
| LLM adapter | `apps/sidecar/app/qa/llm.py` | `AnthropicProvider` (SDK `anthropic`, async stream) và `MockProvider` (dev/test) |

## Sidecar
- Main chọn port trống ngẫu nhiên và sinh `token` 32 byte, truyền qua env `SUPERCHEAT_PORT`, `SUPERCHEAT_TOKEN`. Sidecar chỉ bind `127.0.0.1`.
- Mọi request trừ `/health` cần `Authorization: Bearer <token>`.
- `POST /api/v1/ask` body `{ "question": str, "language": "vi"|"en"|null, "role": str|null }` → `text/event-stream`:
  - `event: delta` `data: {"text": "..."}`
  - `event: done` `data: {"latency_ms": int, "first_token_ms": int, "model": str}`
  - `event: error` `data: {"code": "KEY_MISSING"|"KEY_INVALID"|"RATE_LIMITED"|"LLM_TIMEOUT"|"REFUSED"|"LLM_ERROR", "message": str}`
- Client ngắt kết nối (Esc → `AbortController.abort()`) thì sidecar huỷ stream tới nhà cung cấp.

## LLM
- Provider chọn bằng env `SUPERCHEAT_LLM_PROVIDER` = `anthropic` (mặc định nếu có credential) | `mock`.
- Model mặc định `claude-opus-5-5`, đổi bằng `SUPERCHEAT_MODEL`. Effort `low` vì ưu tiên độ trễ; bật server-side fallback khi bị từ chối (`fallbacks: "default"`).
- Credential: `ANTHROPIC_API_KEY` hoặc profile từ `ant auth login` (SDK tự đọc).

## Quyết định
- Electron + electron-vite + React + TypeScript; sidecar Python 3.13 + FastAPI + uvicorn (ADR-001, ADR-002).
