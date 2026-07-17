"""Find MT5 executable on this machine."""
import os, glob

candidates = [
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
    r"C:\Program Files\MetaTrader 5\terminal.exe",
    r"C:\Program Files (x86)\MetaTrader 5\terminal64.exe",
    r"C:\Program Files (x86)\MetaTrader 5\terminal.exe",
    r"C:\MetaTrader 5\terminal64.exe",
    r"C:\MetaTrader 5\terminal.exe",
]

print("=== Checking common install paths ===")
for p in candidates:
    exists = os.path.exists(p)
    print(f"{'FOUND' if exists else 'not found':8s}  {p}")

print()
print("=== Searching AppData/Roaming/MetaQuotes/Terminal/* ===")
appdata = os.environ.get("APPDATA", "")
for pattern in ["terminal64.exe", "terminal.exe"]:
    matches = glob.glob(os.path.join(appdata, "MetaQuotes", "Terminal", "*", pattern))
    for m in matches:
        print(f"FOUND     {m}")
    if not matches:
        print(f"not found  (AppData) {pattern}")

print()
print("=== Searching C:\\Users\\* for terminal64.exe / terminal.exe ===")
for pattern in ["terminal64.exe", "terminal.exe"]:
    for m in glob.glob(rf"C:\Users\*\AppData\Roaming\MetaQuotes\Terminal\*\{pattern}"):
        print(f"FOUND     {m}")

print()
print("=== Checking Program Files broadly ===")
for root in [r"C:\Program Files", r"C:\Program Files (x86)"]:
    for dirpath, _, files in os.walk(root):
        for f in files:
            if f.lower() in ("terminal64.exe", "terminal.exe"):
                print(f"FOUND     {os.path.join(dirpath, f)}")
        # Don't recurse too deep
        if dirpath.count(os.sep) - root.count(os.sep) > 2:
            break
