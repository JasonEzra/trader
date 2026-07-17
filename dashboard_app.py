"""
dashboard_app.py

Local dashboard for controlling the XAUUSD EMA/ADX strategy running against
a locally installed MetaTrader5 terminal.

SETUP (see README.md for full details):
 1. Credentials are stored in mt5_config.json (auto-created on first run).
 2. pip install -r requirements.txt
 3. Run:  streamlit run dashboard_app.py
 4. It opens in your browser at http://localhost:8501

NOTE: closing the browser tab does NOT stop the strategy - it keeps running
as long as the terminal window running "streamlit run" stays open.
"""

import time
import pandas as pd
import streamlit as st
import MetaTrader5 as mt5
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from mt5_strategy_engine import TradingEngine, load_config, save_config

DASHBOARD_PASSWORD = "jasonbot"

st.set_page_config(page_title="XAUUSD EA Dashboard", layout="wide")

# ─────────────────────────────────── custom CSS for premium feel
st.markdown("""
<style>
  [data-testid="stSidebar"] { background: #0d1117; }
  .block-container { padding-top: 1rem; }
  div[data-testid="metric-container"] {
      background: #161b22; border-radius: 10px; padding: 10px 16px;
  }
  .stButton > button {
      border-radius: 8px; font-weight: 600;
  }
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def get_engine():
    eng = TradingEngine()
    eng.connect()
    eng.start()
    return eng


engine = get_engine()

# ─────────────────────────────────────────────────── login gate
if "authenticated" not in st.session_state:
    st.session_state.authenticated = False

if not st.session_state.authenticated:
    st.title("🔐 Login")
    pw = st.text_input("Dashboard password", type="password")
    if st.button("Login"):
        if pw == DASHBOARD_PASSWORD:
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error("Wrong password.")
    st.stop()

# ─────────────────────────────────────────────────── main layout
st.title("📊 XAUUSD EMA/ADX Strategy Dashboard")

# ═════════════════════════════════════════════════ SIDEBAR
with st.sidebar:

    # ── MT5 Connection Settings ──────────────────────────────────
    st.header("⚙️ MT5 Connection")
    cfg = load_config()

    with st.expander("🔑 Credentials & Paths", expanded=not engine.connected):
        new_login    = st.text_input("Login (account no.)", value=str(cfg.get("login", "")))
        new_password = st.text_input("Password", value=cfg.get("password", ""), type="password")
        new_server   = st.text_input("Server", value=cfg.get("server", ""), placeholder="e.g. MetaQuotes-Demo")
        new_terminal = st.text_input(
            "terminal64.exe path",
            value=cfg.get("terminal_path", ""),
            placeholder=r"C:\Program Files\MetaTrader 5\terminal64.exe",
        )
        new_expert = st.text_input(
            "Expert (.ex5) path",
            value=cfg.get("expert_path", ""),
            placeholder=r"C:\Users\...\MQL5\Experts\MyEA.ex5",
        )

        if st.button("💾 Save Settings", use_container_width=True):
            cfg.update({
                "login":         int(new_login) if new_login.strip().isdigit() else cfg.get("login", 0),
                "password":      new_password,
                "server":        new_server,
                "terminal_path": new_terminal,
                "expert_path":   new_expert,
            })
            save_config(cfg)
            st.success("Settings saved to mt5_config.json ✓")

        if st.button("🔌 Connect / Re-login", type="primary", use_container_width=True):
            # Save first so connect() picks up any edits
            cfg.update({
                "login":         int(new_login) if new_login.strip().isdigit() else cfg.get("login", 0),
                "password":      new_password,
                "server":        new_server,
                "terminal_path": new_terminal,
                "expert_path":   new_expert,
            })
            save_config(cfg)
            with st.spinner("Connecting to MT5…"):
                success = engine.connect()
            if success:
                st.success("Connected ✓")
                st.rerun()
            else:
                st.error("Connection failed — see Activity Log below.")

    st.divider()

    # ── Strategy Settings ────────────────────────────────────────
    st.header("📈 Strategy Settings")
    p = engine.params

    p.symbol = st.text_input("Symbol", p.symbol)

    tf_options = {
        "M1": mt5.TIMEFRAME_M1, "M3": mt5.TIMEFRAME_M3, "M5": mt5.TIMEFRAME_M5,
        "M15": mt5.TIMEFRAME_M15, "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4,
    }
    tf_label   = st.selectbox("Timeframe", list(tf_options.keys()), index=1)
    p.timeframe = tf_options[tf_label]

    st.subheader("Filters")
    p.adx_threshold    = st.number_input("ADX Threshold", value=float(p.adx_threshold))
    p.separation_points = st.number_input("EMA Separation (points)", value=float(p.separation_points))
    p.chop_lookback     = st.number_input("Chop Lookback (candles)", value=int(p.chop_lookback), step=1)
    p.chop_min_count    = st.number_input("Chop Min Count (trigger)", value=int(p.chop_min_count), step=1)

    st.subheader("Risk Management")
    p.sl_points = st.number_input("Stop Loss (points)", value=int(p.sl_points), step=10)
    p.tp_points = st.number_input("Take Profit (points)", value=int(p.tp_points), step=10)

    p.use_compounding = st.checkbox("Use Compounding (% risk)", value=p.use_compounding)
    if p.use_compounding:
        p.risk_percent = st.number_input("Risk % of balance per trade", value=float(p.risk_percent))
        p.max_lot_cap  = st.number_input(
            "Max Lot Cap (hard safety ceiling)", value=float(p.max_lot_cap), step=0.1,
            help="Never trade more than this many lots in one order.",
        )
        p.max_margin_utilization = st.slider(
            "Max % of free margin per order", min_value=0.05, max_value=1.0,
            value=float(p.max_margin_utilization), step=0.05,
        )
    else:
        p.fixed_lot = st.number_input("Fixed Lot Size", value=float(p.fixed_lot), step=0.01, format="%.2f")

    p.use_layering = st.checkbox("Use Layering (pyramiding)", value=p.use_layering)
    if p.use_layering:
        p.max_layers       = st.number_input("Max Layers", value=int(p.max_layers), step=1, min_value=1)
        p.layer_step_points = st.number_input("Layer Step (points)", value=int(p.layer_step_points), step=10)

    st.divider()
    if engine.running:
        st.caption("⚠️ Stop strategy before changing settings.")

    st.divider()
    if st.button("🛑 Shutdown Dashboard", type="primary", use_container_width=True):
        st.warning("Shutting down dashboard server...")
        import os, signal
        time.sleep(1)
        os.kill(os.getpid(), signal.SIGINT)

    st.divider()
    if st.button("🚪 Log out"):
        st.session_state.authenticated = False
        st.rerun()


# ═════════════════════════════════════════════ MAIN CONTENT

# ── Connection status bar ────────────────────────────────────────
col1, col2, col3 = st.columns(3)

with col1:
    if not engine.connected:
        if st.button("🔌 Connect to MT5"):
            with st.spinner("Connecting…"):
                engine.connect()
            st.rerun()
    else:
        acct = engine.get_account_status()
        label = f"#{acct['login']}" if acct else "?"
        st.success(f"Connected  ·  {label}")

with col2:
    if not engine.running:
        if st.button("▶️ Start Strategy", disabled=not engine.connected):
            engine.start()
            st.rerun()
    else:
        if st.button("⏹ Stop Strategy"):
            engine.stop()
            st.rerun()

with col3:
    status_color = "🟢" if engine.running else "🔴"
    st.metric("Status", f"{status_color} {'RUNNING' if engine.running else 'STOPPED'}")

st.divider()

# ── Price chart ──────────────────────────────────────────────────
if engine.connected:
    p          = engine.params
    fast_label = f"EMA{p.fast_ema}"
    slow_label = f"EMA{p.slow_ema}"
    st.subheader(f"{p.symbol} Candlestick · {fast_label} (green) · {slow_label} (red)")
    df = engine.fetch_data(count=100)
    if df is not None:
        df_c = engine.compute_indicators(df)
        fig  = make_subplots(
            rows=2, cols=1, shared_xaxes=True,
            row_heights=[0.72, 0.28], vertical_spacing=0.03,
            subplot_titles=("", "ADX"),
        )
        fig.add_trace(go.Candlestick(
            x=df_c["time"], open=df_c["open"], high=df_c["high"],
            low=df_c["low"], close=df_c["close"], name="Price",
            increasing_line_color="#26a69a", decreasing_line_color="#ef5350",
            increasing_fillcolor="#26a69a", decreasing_fillcolor="#ef5350",
        ), row=1, col=1)
        fig.add_trace(go.Scatter(
            x=df_c["time"], y=df_c["ema_fast"], name=fast_label,
            line=dict(color="#00e676", width=1.5), mode="lines",
        ), row=1, col=1)
        fig.add_trace(go.Scatter(
            x=df_c["time"], y=df_c["ema_slow"], name=slow_label,
            line=dict(color="#ff1744", width=1.5), mode="lines",
        ), row=1, col=1)
        fig.add_trace(go.Scatter(
            x=df_c["time"], y=df_c["adx"], name="ADX",
            line=dict(color="#ab47bc", width=1.5),
            fill="tozeroy", fillcolor="rgba(171,71,188,0.10)", mode="lines",
        ), row=2, col=1)
        fig.add_hline(
            y=p.adx_threshold, line_dash="dot",
            line_color="#ffa726", line_width=1,
            annotation_text=f"ADX {p.adx_threshold:.0f}",
            annotation_font_color="#ffa726",
            row=2, col=1,
        )
        fig.update_layout(
            template="plotly_dark", paper_bgcolor="#0e1117", plot_bgcolor="#0e1117",
            margin=dict(l=0, r=0, t=10, b=0), height=560,
            legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1, font=dict(size=12)),
            xaxis_rangeslider_visible=False, xaxis2_rangeslider_visible=False,
        )
        fig.update_yaxes(gridcolor="#1e2130", showgrid=True)
        fig.update_xaxes(gridcolor="#1e2130", showgrid=False)
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No data available to display chart.")

st.divider()

# ── Account info ─────────────────────────────────────────────────
if engine.connected:
    acct = engine.get_account_status()
    if acct:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Balance",     f"${acct['balance']:.2f}")
        c2.metric("Equity",      f"${acct['equity']:.2f}")
        c3.metric("Floating P/L", f"${acct['profit']:.2f}")
        c4.metric("Free Margin", f"${acct['margin_free']:.2f}")

    st.divider()

    pos = engine.get_open_position()
    col_pos, col_manual = st.columns(2)

    with col_pos:
        st.subheader("Open Position")
        if pos:
            st.write({
                "Type":          "BUY" if pos.type == mt5.POSITION_TYPE_BUY else "SELL",
                "Volume":        pos.volume,
                "Open Price":    pos.price_open,
                "Current Price": pos.price_current,
                "SL":            pos.sl,
                "TP":            pos.tp,
                "Profit":        pos.profit,
                "Layers so far": engine.layer_count,
            })
        else:
            st.write("No open position.")

    with col_manual:
        st.subheader("Manual Trading")
        m_col1, m_col2 = st.columns(2)
        with m_col1:
            if st.button("📈 Manual BUY", use_container_width=True):
                engine.open_position("BUY")
                st.rerun()
        with m_col2:
            if st.button("📉 Manual SELL", use_container_width=True):
                engine.open_position("SELL")
                st.rerun()
        if st.button("❌ Close Position", type="primary", disabled=pos is None, use_container_width=True):
            engine.close_position()
            st.rerun()

    st.divider()

    st.subheader("📝 Trade History (Last 7 Days)")
    history = engine.get_trade_history(days=7)
    if history:
        hist_df = pd.DataFrame(history)
        hist_df = hist_df[["time", "ticket", "type", "entry", "volume", "price", "profit", "commission", "swap"]]
        
        def color_profit(val):
            try:
                v = float(val)
                color = '#00e676' if v > 0 else '#ff1744' if v < 0 else 'white'
                return f'color: {color}'
            except:
                return ''
                
        st.dataframe(
            hist_df.style.map(color_profit, subset=['profit']),
            use_container_width=True,
            hide_index=True
        )
    else:
        st.write("No trades found in the last 7 days.")

else:
    st.info("🔌 Click 'Connect to MT5' above, or use the 'Connect / Re-login' button in the sidebar.")

st.divider()

# ── Activity log ─────────────────────────────────────────────────
st.subheader("📋 Activity Log")
log_box = st.container(height=300)
with log_box:
    for line in reversed(engine.logs[-100:]):
        st.text(line)

# ── Auto-refresh ─────────────────────────────────────────────────
if engine.running:
    time.sleep(2)
    st.rerun()
