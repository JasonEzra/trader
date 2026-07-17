# XAUUSD EMA/ADX Strategy Dashboard

A local web dashboard that runs your EMA9/EMA21 + ADX(14) + chop-filter
strategy against a running MetaTrader 5 terminal, controlled through a
browser instead of being attached to an MT5 chart as an EA.

Logic is a 1:1 port of the `XAUUSD_EMA_ADX_EA_v2` MQL5 EA (same crossover
pattern, same filters, same compounding/layering options) - just running as
a Python process instead of inside MT5.

## Why this instead of the MQL5 EA?

- Settings persist in the dashboard itself, so you don't need to re-attach
  the EA and re-enter every input each time you reopen a chart.
- You get a live web UI showing balance, equity, open position, and a
  running log, without digging through MT5's Journal tab.

**What this does NOT fix:** if your PC or the MT5 terminal is off, nothing
runs - same as before. This only survives *MT5 restarts*, not *PC shutdowns*.
For true 24/7 uptime independent of your own computer, you'd need to run
both MT5 and this script on a Windows VPS instead - that's a separate,
bigger step, let me know if you want to go there later.

## Requirements

- **Windows only** - the `MetaTrader5` Python package requires the MT5
  terminal's local API, which is Windows-specific.
- MetaTrader 5 terminal installed and logged into your account (demo or live).
- Python 3.9+

## Setup

1. **Open MT5 and log in** to your account normally. Leave the terminal running.

2. **Enable Algo Trading** - click the "Algo Trading" button in the MT5
   toolbar so it's green/enabled. Orders sent from Python will be rejected
   otherwise, exactly like an EA would be.

3. **Install dependencies:**
   ```
   pip install -r requirements.txt
   ```

4. **Change the dashboard password** - open `dashboard_app.py` and edit:
   ```python
   DASHBOARD_PASSWORD = "changeme123"  # change this
   ```

5. **Run the dashboard:**
   ```
   streamlit run dashboard_app.py
   ```
   This opens `http://localhost:8501` in your browser automatically.

6. **In the browser:**
   - Log in with your dashboard password
   - Adjust strategy settings in the left sidebar (defaults match the M3
     XAUUSD setup from earlier testing)
   - Click **Connect to MT5**
   - Click **Start Strategy**

The log panel at the bottom shows the same PASS/FAIL filter diagnostics
you saw in the MT5 Journal tab, updated live.

## Stopping it

Click **Stop Strategy** in the dashboard first (this cleanly exits the
trading loop without closing any open position). Closing the browser tab
does *not* stop it - the strategy keeps running as long as the terminal
window running `streamlit run` stays open. To fully stop, close that
terminal window (Ctrl+C, then close it).

## Important notes before using this live

- **Test on a demo account first.** This is new code that hasn't been
  through the same backtesting you did with the MQL5 version in Strategy
  Tester - there's no equivalent "tester" for this Python version, so the
  first real validation is watching it run live on a demo account.
- The chop filter, ADX filter, and EMA separation filter all use the same
  point-based defaults discussed earlier (tuned for M3) - adjust in the
  sidebar if you switch timeframes.
- Compounding and layering are both ON by default, matching the last MQL5
  version. Turn them off in the sidebar if you want to retest the simpler
  fixed-lot, no-layering version first.
