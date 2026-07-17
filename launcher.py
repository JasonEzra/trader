"""
launcher.py

Wraps the Streamlit dashboard in a native desktop window using pywebview,
so the app behaves like a standalone application with no browser required.

Usage:
    python launcher.py   (or via run_app.bat)
"""

import subprocess
import sys
import time
import urllib.request
import os

PORT = 8501
URL  = f"http://localhost:{PORT}"


def wait_for_server(timeout: int = 30) -> bool:
    """Poll until Streamlit is accepting connections or timeout expires."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(URL, timeout=1)
            return True
        except Exception:
            time.sleep(0.5)
    return False


def main():
    try:
        import webview
    except ImportError:
        sys.exit(
            "ERROR: pywebview is not installed.\n"
            "Run:  .\\venv\\Scripts\\pip.exe install pywebview"
        )

    # ── 1. Start Streamlit as a background process ─────────────────────────
    base_dir = os.path.dirname(os.path.abspath(__file__))
    venv_python = os.path.join(base_dir, "venv", "Scripts", "python.exe")
    python_exe = venv_python if os.path.exists(venv_python) else sys.executable

    print(f"Using Python: {python_exe}", flush=True)
    print("Starting Streamlit server…", flush=True)

    proc = subprocess.Popen(
        [
            python_exe, "-m", "streamlit", "run", "dashboard_app.py",
            "--server.port", str(PORT),
            "--server.headless", "true",
            "--browser.gatherUsageStats", "false",
        ],
        cwd=base_dir,
    )

    # ── 2. Wait for Streamlit to be ready ──────────────────────────────────
    if not wait_for_server(timeout=30):
        proc.terminate()
        sys.exit("ERROR: Streamlit did not start within 30 seconds.")

    print("Server ready — opening window…", flush=True)

    # ── 3. Open native window ──────────────────────────────────────────────
    window = webview.create_window(
        title="XAUUSD EA Dashboard",
        url=URL,
        width=1280,
        height=800,
        min_size=(900, 600),
        resizable=True,
    )

    def on_closed():
        proc.terminate()

    window.events.closed += on_closed

    webview.start()
    proc.wait()


if __name__ == "__main__":
    main()

