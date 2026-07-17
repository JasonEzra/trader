@echo off
cd /d "E:\jason\bot"

echo === Checking Python ===
.\venv\Scripts\python.exe --version

echo === Checking pywebview ===
.\venv\Scripts\python.exe -c "import webview; print('pywebview OK')" 2>&1
if errorlevel 1 (
    echo pywebview NOT installed - installing now...
    .\venv\Scripts\pip.exe install pywebview
)

echo === Launching MT5 terminal (if not already running) ===
.\venv\Scripts\python.exe -c "from mt5_strategy_engine import TradingEngine; e=TradingEngine(); e._launch_mt5_if_needed('')" 2>&1

echo === Running launcher ===
.\venv\Scripts\python.exe launcher.py
pause
