"""Entry point for the frozen (PyInstaller) sidecar shipped inside the installer (US-12)."""

from app.main import run

if __name__ == "__main__":
    run()
