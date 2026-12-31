# SuperCheat: guide for coding agents

Desktop overlay that transcribes meetings locally and streams LLM answers. Two processes:
`apps/desktop` (Electron + React + TypeScript) and `apps/sidecar` (Python, FastAPI).
Features and end-user docs are in [README.md](README.md).

## Binding rules

[specs/constitution.md](specs/constitution.md) (Vietnamese) governs every spec, plan, task and PR. In English:

1. The spec is the source of truth. If code and spec differ, fix one of them in the same PR.
2. Meeting data never leaves the machine, except audio sent to STT and prompts sent to the LLM the user chose.
3. Never store audio. Never write API keys or transcripts to logs.
4. Every provider call goes through an adapter with a common interface, so providers can be swapped without touching callers.
5. Answers must stream. Nothing may block the UI for more than 100 ms.
6. Every acceptance criterion has a test carrying its id (`US-xx-ACy`). A PR that adds an AC without a test is not merged.

Specs are in `specs/00N-*/{spec,plan,tasks}.md`, also in Vietnamese. Some plan details are out of date (see Known gaps).

## Commands (Windows, PowerShell)

Needs Python 3.11+ and Node 22.12+ (required by Electron 45; the README's "20+" is too low).

```powershell
# Sidecar, from apps/sidecar
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q -k US_05      # one story

# Desktop, from apps/desktop
npm ci
npm run typecheck
npm run build           # bundles main/preload/renderer into out/; does not typecheck
npm run dev             # starts the sidecar itself; set an API key in Settings
npm run dev:mock        # mock LLM, no API key; speech-to-text is still real Whisper
npm run build:sidecar   # PyInstaller bundle + Whisper models -> apps/sidecar/dist/
npm run dist            # NSIS installer -> apps/desktop/release/ (run build:sidecar first)
```

Before finishing, run pytest for sidecar changes, and typecheck + build for desktop changes. There is no linter and there are no desktop tests.

CI runs the same checks on PRs and `main`. A `v*` tag matching the `version` in `apps/desktop/package.json` builds the Windows installer into a draft GitHub Release.

## How the processes talk

- Electron main (`src/main/index.ts`) picks a free port and a random token, then spawns the sidecar (`.venv` Python running `-m app.main`; the PyInstaller exe when packaged). Configuration goes in through env vars; the sidecar binds `127.0.0.1` only.
- The renderer gets `{ baseUrl, token }` over IPC (`window.supercheat.sidecar()`), then calls the sidecar **directly**. Main only proxies API-key saving.
- HTTP: `/api/v1/*` with `Authorization: Bearer <token>`; only `/health` is open. New routes need `dependencies=auth`.
- SSE: `POST /api/v1/ask` emits `delta`, `done`, `error`. Aborting the fetch cancels the provider stream.
- WebSocket: `/ws/live?session_id=&token=` (no `/api/v1` prefix). Audio frames are 1 channel byte (0 = me, 1 = them) + PCM16 LE mono 16 kHz; everything else is JSON, listed in the `live.py` docstring. Close codes: 4401 bad token, 4404 unknown session.
- Overlay and Manager are the same renderer bundle, selected by the URL hash (`main.tsx`).

Env vars set by main: `SUPERCHEAT_PORT`, `_TOKEN`, `_PARENT_PID` (sidecar exits when the parent dies), `_DB_KEY`, `_DATA_DIR`, `_API_KEY`, and when packaged `_MODELS_DIR`, `_BUNDLED_MODELS`.
Useful overrides: `SUPERCHEAT_LLM_PROVIDER` (beats the UI setting; `mock` works), `SUPERCHEAT_STT=mock`, `SUPERCHEAT_MODEL` / `_GEMINI_MODEL` / `_GROQ_MODEL` / `_GROQ_VISION_MODEL`, `SUPERCHEAT_SIDECAR_DIR`, `SUPERCHEAT_ALLOW_CAPTURE=1` (lets you screenshot the overlay).

## Where to make common changes

**LLM provider**
1. `app/qa/llm.py`: a class implementing `LLMProvider` (`model`, `stream`, `summarize`, `check`), raising `LLMError` with the existing codes (`KEY_MISSING`, `KEY_INVALID`, `RATE_LIMITED`, `LLM_TIMEOUT`, `REFUSED`, `LLM_ERROR`).
2. Same file: branches in `_build_provider` **and** `active_model_name`. Unknown names silently fall through to Anthropic.
3. `app/settings.py`: the `llm_provider` Literal in both `Settings` and `SettingsPatch`.
4. Renderer: the `Settings` type in `api.ts`; in `Manager.tsx`, the provider `<option>`, the "No key saved" hint and the key placeholder.
5. `tests/test_<provider>.py`: fake HTTP as in `test_groq.py`. Update the README provider list.

**Setting**
1. `app/settings.py`: `Settings` (with default) and `SettingsPatch` (optional). No DB migration: settings are key/value rows. `None` in a patch means "unchanged", so a setting cannot be reset to null.
2. Renderer: the `Settings` type in `api.ts` and a control in `SettingsView` (`Manager.tsx`). Saving through `save()` / `set()` there notifies the other window and any live session.
3. The code that uses it. If main needs it, also add IPC, as `hide_from_share` does. The hotkey is not in `Settings`: main stores it in `prefs.json`.

**IPC call**: handler in `src/main/index.ts` + method in `src/preload/index.ts`. Renderer types derive from the preload.

**Live event**: `app/live.py` (and its docstring), the `LiveEvent` union in `live.ts`, `onEvent` in `LivePanel.tsx`.

**DB column**: the schema is only `CREATE TABLE IF NOT EXISTS`, with no migrations, so existing databases need an explicit `ALTER TABLE`. Several INSERTs are positional and must be updated too.

## Tests

- Name tests after the criterion, with underscores: `test_US_11_AC1_consent_required`.
- `tests/conftest.py` forces mock LLM, mock STT and a temp data dir before `app.main` is imported. Tests must not need network, keys or models.
- `MockEngine` returns a fixed script in order and is cached in `app.stt.engine._engines`. Clear that dict in any new test that depends on which line comes next.

## Security and privacy invariants

- API key and DB key live in main's `secrets.json`, encrypted with `safeStorage`. Never put them in `Settings`, the DB or renderer storage; show the key only masked.
- Encrypt any new column holding meeting content with `Store.enc` (`*_enc` columns).
- Creating a session requires `consent: true` (`400 CONSENT_REQUIRED`).
- Keep `contextIsolation`, `sandbox`, `nodeIntegration: false` and the CSP in `index.html`. The renderer may connect only to localhost, so external calls belong in the sidecar.
- Keep uvicorn at `log_level="warning"`: the WebSocket token is in the URL, and request logs would expose it.
- Transcript, question, role and screenshots are untrusted data in prompts. Keep the tags and the warning in `app/qa/prompts.py`, and keep per-request data out of the system prompts.

## Gotchas

- Clone to a short path. Deep paths break native DLL loading (`_cffi_backend: The filename or extension is too long`).
- `npm ci` does not download the Electron binary. It is fetched on first launch, or run `node node_modules/electron/install.js`.
- The first sidecar start downloads about 600 MB of Whisper models to `apps/sidecar/models/`.
- `build_sidecar.ps1` runs pip from `.venv`, so a uv-created venv without pip fails.
- The sidecar does not hot-reload: restart the app after Python changes. Main/preload changes need a restart too, or `npm run dev -- --watch`.
- One API key is stored for all providers, so switching provider means entering a new key.
- Dev data is in `%APPDATA%/supercheat-desktop`, installed-app data in `%APPDATA%/SuperCheat`.

## Known gaps (do not copy as precedent)

- `SUPERCHEAT_DEBUG=1` prints transcript text to stderr, against rule 3.
- Most acceptance criteria have no test with their full id, against rule 6.
- Session titles and settings, including the role prompt, are stored unencrypted.
- The plans predate Groq and Gemini (the default is now `gemini`) and give the WebSocket path as `/api/v1/ws/live`.
