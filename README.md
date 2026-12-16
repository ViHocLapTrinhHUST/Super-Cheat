# SuperCheat – Real-Time AI Meeting & Interview Copilot

An always-on-top, stealth desktop overlay (Windows / macOS) that listens to your meeting in real time, transcribes both sides locally with Whisper, detects questions automatically, and streams concise AI-generated answers in under a second.

---

## Features

- **Live Meeting Transcription (100% Local STT):** Captures system audio (`Them`) and your microphone (`Me`) using bundled `faster-whisper` models (`base` for instant live preview, `small` for accurate finals). Audio never leaves your machine.
- **Ultra-Fast AI Answers:** Supports multiple LLM providers out of the box:
  - **Groq (`llama-3.3-70b-versatile` + `llama-4-scout` vision)** — recommended, **~0.3–0.6s** response time, free tier available.
  - **Google Gemini (`gemini-flash-lite-latest`)** — free tier via Google AI Studio with automatic multi-model fallback.
  - **Anthropic Claude** — supported via official SDK.
- **Quick Ask:** Type questions, save frequently used prompts for **1-click** answers, and click any detected question directly from the **Live Transcript** list.
- **Stealth Overlay:** Enabled with OS content protection by default (`SetWindowDisplayAffinity` / `setContentProtection`), making the overlay **invisible in screen shares and screenshots** (Zoom, Google Meet, Microsoft Teams, Snipping Tool).
- **Meeting History & Summaries:** Encrypted local SQLite storage with full-text search, automatic post-meeting summaries & action items, and 1-click Markdown export.

---

## Quick Start (For End Users – Windows)

> **No coding or Python/Node setup required.** The Windows installer bundles the app, local Python sidecar, and offline Whisper speech-to-text models (~773 MB).

### 1. Download & Install
1. Go to the [**Releases**](https://github.com/ViHocLapTrinhHUST/Super-Cheat/releases) page of this repository.
2. Download **`SuperCheat-Setup-0.1.0.exe`** and run it.
   - *(If Windows SmartScreen shows a warning for an unsigned installer, click **More info → Run anyway**.)*

### 2. Add a Free AI API Key (Recommended: Groq)
1. Create a free API key at **[console.groq.com/keys](https://console.groq.com/keys)** (`gsk_...`).
   - *(Alternatively, create a free Gemini key at **[aistudio.google.com/apikey](https://aistudio.google.com/apikey)** or use a Claude API key.)*
2. Open **SuperCheat** → click the **⚙ Settings** icon → **AI & API Key**.
3. Select **Groq · Llama 3.3 70B (Ultra-fast ~0.4s · free tier)**.
4. Paste your API key → click **Test** → **Save**.

### 3. Start a Live Session
- Click **Live → Start Listening**.
- Use headphones so system audio (`Them`) and microphone (`Me`) stay cleanly separated.
- **Tip for fastest speed (~0.4s):** Keep **Use screen capture as context** turned **OFF** unless you need the AI to read code or slides on your screen.

---

## Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl + Shift + Space` | Toggle overlay visibility without stealing focus (customizable in Settings) |
| `Enter` | Submit question in Quick Ask (`Shift + Enter` for a new line) |
| `Esc` | Stop streaming answer, or hide overlay if idle |
| `Alt + ↑` / `Alt + ↓` | Navigate previous / next answer in Quick Ask |

---

## Project Structure

```text
apps/
  desktop/   Electron + React + TypeScript (overlay, history, settings, tray)
  sidecar/   FastAPI local backend on 127.0.0.1 (Groq / Gemini / Claude, faster-whisper STT, encrypted SQLite)
specs/       Product specs, architecture plans, and task lists
```

---

## Development & Building from Source

### Prerequisites
- **Python 3.11+**
- **Node.js 20+**

### Run in Development Mode
```powershell
# 1. Setup Python sidecar
cd apps/sidecar
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m pytest -q

# 2. Setup & run Desktop app
cd ..\desktop
npm install
npm run dev        # live mode (configure API key in Settings)
# or:
npm run dev:mock   # mock LLM mode (no API key needed)
```

### Build Windows Installer (`.exe`)
```powershell
cd apps/desktop
npm run build:sidecar   # PyInstaller bundle + Whisper models -> apps/sidecar/dist/
npm run dist            # Electron NSIS installer -> apps/desktop/release/SuperCheat-Setup-0.1.0.exe
```

For macOS, run `npm run dist:mac` on a Mac (sidecar must also be built on macOS).

---

## Privacy & Security

- **Zero audio recording:** Audio streams are processed in memory and discarded immediately.
- **Local encryption:** API keys are stored via the OS keychain (`safeStorage`), and meeting transcripts/Q&A are encrypted in a local SQLite database.
- **Consent prompt:** Requires confirming participant notice before starting a live session.
