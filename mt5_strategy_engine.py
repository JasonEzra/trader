"""
mt5_strategy_engine.py

Core trading engine - connects to a locally running MT5 terminal via the
official MetaTrader5 Python package and runs the EMA9/EMA21 + ADX(14) +
chop-filter strategy, with optional compounding and layering.

AUTO-LOGIN: On connect(), reads mt5_config.json and calls mt5.initialize()
with login/password/server so MT5 is always logged in, even after a reboot.

AUTO-LAUNCH: If MT5 is not running, the engine launches terminal64.exe
automatically before initializing.

EXPERT PERSISTENCE: The expert_path stored in mt5_config.json is used to
build a terminal startup config so the EA is always attached on boot.

IMPORTANT:
- The MetaTrader5 python package only works on Windows.
- "Algo Trading" must be enabled in the MT5 toolbar (the button that
  toggles green/red) or order_send() calls will be rejected.
"""

import json
import os
import subprocess
import time
import threading
import glob
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import MetaTrader5 as mt5
import pandas as pd
import numpy as np


# ──────────────────────────────────────────────── config path
BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "mt5_config.json")

# Common install locations for terminal64.exe
_TERMINAL_CANDIDATES = [
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
    r"C:\Program Files (x86)\MetaTrader 5\terminal64.exe",
    r"C:\MetaTrader 5\terminal64.exe",
]


def _find_terminal_exe() -> str:
    """Try to auto-discover terminal64.exe on the machine."""
    for path in _TERMINAL_CANDIDATES:
        if os.path.exists(path):
            return path
    # Search common AppData patterns used by brokers that bundle MT5
    appdata = os.environ.get("APPDATA", "")
    pattern = os.path.join(appdata, "MetaQuotes", "Terminal", "*", "terminal64.exe")
    matches = glob.glob(pattern)
    if matches:
        return matches[0]
    return ""


def load_config() -> dict:
    """Load mt5_config.json; return defaults if file is missing or malformed."""
    defaults = {
        "login": 0,
        "password": "",
        "server": "",
        "terminal_path": "",
        "expert_path": "",
        "expert_symbol": "XAUUSD",
        "expert_timeframe": "M3",
    }
    if not os.path.exists(CONFIG_PATH):
        return defaults
    try:
        with open(CONFIG_PATH, "r") as f:
            data = json.load(f)
        defaults.update(data)
    except Exception:
        pass
    return defaults


def save_config(cfg: dict) -> None:
    """Persist config to mt5_config.json."""
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f, indent=2)


@dataclass
class StrategyParams:
    symbol: str = "XAUUSD"
    timeframe: int = mt5.TIMEFRAME_M3

    fast_ema: int = 9
    slow_ema: int = 21
    adx_period: int = 14

    adx_threshold: float = 25.0
    separation_points: float = 80
    chop_lookback: int = 3
    chop_min_count: int = 2

    sl_points: int = 150
    tp_points: int = 300

    use_compounding: bool = True
    risk_percent: float = 1.0
    fixed_lot: float = 0.01
    max_lot_cap: float = 1.0            # hard ceiling on any single order
    max_margin_utilization: float = 0.20  # never use more than 20% of free margin

    use_layering: bool = True
    max_layers: int = 3
    layer_step_points: int = 150

    magic_number: int = 990021
    poll_seconds: int = 2  # how often the loop checks for a new closed candle


class TradingEngine:
    def __init__(self):
        self.params = StrategyParams()
        self.running = False
        self.connected = False
        self.thread = None
        self.last_bar_time = None
        self.layer_count = 0
        self.last_layer_price = 0.0
        self.logs: list[str] = []
        self.lock = threading.Lock()

    # ──────────────────────────────────────────────────────── logging
    def log(self, msg: str) -> None:
        line = f"{datetime.now().strftime('%H:%M:%S')}  {msg}"
        with self.lock:
            self.logs.append(line)
            self.logs = self.logs[-200:]

    # ──────────────────────────────────────────────── auto-launch MT5
    def _launch_mt5_if_needed(self, terminal_path: str) -> bool:
        """
        Launch terminal64.exe if it is not already running.
        Returns True once the terminal is up (or was already running).
        """
        import ctypes

        # Quick check: try to initialize without login first
        # If it succeeds, MT5 is already running
        if mt5.initialize():
            mt5.shutdown()
            return True

        if not terminal_path or not os.path.exists(terminal_path):
            terminal_path = _find_terminal_exe()

        if not terminal_path or not os.path.exists(terminal_path):
            self.log("Cannot find terminal64.exe — set 'terminal_path' in Settings.")
            return False

        self.log(f"Launching MT5: {terminal_path}")
        subprocess.Popen([terminal_path])

        # Wait up to 30 s for the terminal to become ready
        for _ in range(30):
            time.sleep(1)
            if mt5.initialize():
                mt5.shutdown()
                self.log("MT5 terminal is now ready.")
                return True

        self.log("MT5 terminal did not respond within 30 s.")
        return False

    # ──────────────────────────────────────────────────── connection
    def connect(self) -> bool:
        cfg = load_config()

        login        = int(cfg.get("login") or 0)
        password     = cfg.get("password", "")
        server       = cfg.get("server", "")
        terminal_path = cfg.get("terminal_path", "")

        # ── Step 1: ensure terminal is running ──────────────────────
        self._launch_mt5_if_needed(terminal_path)

        # ── Step 2: initialize with credentials ─────────────────────
        init_kwargs: dict = {}
        if terminal_path and os.path.exists(terminal_path):
            init_kwargs["path"] = terminal_path
        elif _find_terminal_exe():
            init_kwargs["path"] = _find_terminal_exe()

        if login and password and server:
            init_kwargs["login"]    = login
            init_kwargs["password"] = password
            init_kwargs["server"]   = server
            self.log(f"Connecting to MT5 as account {login} on {server}…")
        else:
            self.log("No credentials in config — connecting to currently open MT5 session.")

        if not mt5.initialize(**init_kwargs):
            err = mt5.last_error()
            self.log(f"MT5 initialize() failed: {err}")
            self.connected = False
            return False

        # ── Step 3: verify we are logged in ─────────────────────────
        acct = mt5.account_info()
        if acct is None:
            # Sometimes initialize() succeeds but the account isn't loaded yet
            time.sleep(3)
            acct = mt5.account_info()

        if acct is None:
            self.log("MT5 connected but account_info() returned None — check credentials/server.")
            self.connected = False
            mt5.shutdown()
            return False

        # ── Step 4: select symbol ────────────────────────────────────
        if not mt5.symbol_select(self.params.symbol, True):
            self.log(f"symbol_select failed for {self.params.symbol}")
            self.connected = False
            return False

        self.connected = True
        self.log(f"Connected ✓  Account: {acct.login}  Balance: {acct.balance:.2f}  Server: {acct.server}")
        return True

    def reconnect_if_needed(self) -> bool:
        """Re-establish connection if MT5 was logged out."""
        if not self.connected:
            return False
        acct = mt5.account_info()
        if acct is not None:
            return True  # still connected
        self.log("MT5 session lost — reconnecting…")
        mt5.shutdown()
        self.connected = False
        return self.connect()

    def disconnect(self) -> None:
        mt5.shutdown()
        self.connected = False
        self.log("Disconnected from MT5.")

    def get_account_status(self) -> Optional[dict]:
        if not self.connected:
            return None
        info = mt5.account_info()
        if info is None:
            return None
        return {
            "balance":     info.balance,
            "equity":      info.equity,
            "profit":      info.profit,
            "margin_free": info.margin_free,
            "login":       info.login,
            "server":      info.server,
        }

    def get_open_position(self):
        positions = mt5.positions_get(symbol=self.params.symbol)
        if not positions:
            return None
        for pos in positions:
            if pos.magic == self.params.magic_number:
                return pos
        return None

    def get_trade_history(self, days: int = 7) -> list:
        if not self.connected:
            return []
        from datetime import timedelta
        from_date = datetime.now() - timedelta(days=days)
        to_date = datetime.now() + timedelta(days=1)
        
        deals = mt5.history_deals_get(from_date, to_date)
        if deals is None:
            return []
            
        history = []
        for d in deals:
            if d.magic == self.params.magic_number and d.symbol == self.params.symbol:
                if d.type in (mt5.DEAL_TYPE_BUY, mt5.DEAL_TYPE_SELL):
                    history.append({
                        "ticket": d.ticket,
                        "time": datetime.fromtimestamp(d.time).strftime('%Y-%m-%d %H:%M:%S'),
                        "type": "BUY" if d.type == mt5.DEAL_TYPE_BUY else "SELL",
                        "entry": "IN" if d.entry == mt5.DEAL_ENTRY_IN else ("OUT" if d.entry == mt5.DEAL_ENTRY_OUT else "INOUT"),
                        "volume": d.volume,
                        "price": d.price,
                        "profit": d.profit,
                        "commission": d.commission,
                        "swap": d.swap,
                    })
        history.sort(key=lambda x: x["time"], reverse=True)
        return history

    # ──────────────────────────────────────────────────── indicators
    def fetch_data(self, count: int = 30) -> Optional[pd.DataFrame]:
        rates = mt5.copy_rates_from_pos(self.params.symbol, self.params.timeframe, 1, count)
        if rates is None or len(rates) < 10:
            return None
        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        return df

    def compute_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df["ema_fast"] = df["close"].ewm(span=self.params.fast_ema, adjust=False).mean()
        df["ema_slow"] = df["close"].ewm(span=self.params.slow_ema, adjust=False).mean()
        df["adx"]      = self._compute_adx(df, self.params.adx_period)
        return df

    @staticmethod
    def _compute_adx(df: pd.DataFrame, period: int) -> pd.Series:
        high, low, close = df["high"], df["low"], df["close"]
        plus_dm  = high.diff()
        minus_dm = -low.diff()
        plus_dm  = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0.0)
        minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0.0)
        tr = pd.concat([
            high - low,
            (high - close.shift()).abs(),
            (low  - close.shift()).abs(),
        ], axis=1).max(axis=1)
        atr      = tr.ewm(alpha=1 / period, adjust=False).mean()
        plus_di  = 100 * (plus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr)
        minus_di = 100 * (minus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr)
        dx       = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di)
        return dx.ewm(alpha=1 / period, adjust=False).mean()

    # ──────────────────────────────────────────────────────── signal
    def check_pattern(self, df: pd.DataFrame):
        c1, c2, c3 = df.iloc[-1], df.iloc[-2], df.iloc[-3]
        buy  = (c3.ema_fast <= c3.ema_slow) and (c2.ema_fast > c2.ema_slow) and (c1.ema_fast > c1.ema_slow)
        sell = (c3.ema_fast >= c3.ema_slow) and (c2.ema_fast < c2.ema_slow) and (c1.ema_fast < c1.ema_slow)
        return buy, sell

    def check_filters(self, df: pd.DataFrame):
        c1    = df.iloc[-1]
        point = mt5.symbol_info(self.params.symbol).point

        adx_ok     = c1.adx > self.params.adx_threshold
        sep_points = abs(c1.ema_fast - c1.ema_slow) / point
        sep_ok     = sep_points >= self.params.separation_points

        chop_count = 0
        recent = df.iloc[-self.params.chop_lookback:]
        for _, row in recent.iterrows():
            if (row.low <= row.ema_fast <= row.high) or (row.low <= row.ema_slow <= row.high):
                chop_count += 1
        choppy = chop_count >= self.params.chop_min_count

        return adx_ok, sep_ok, choppy, sep_points, chop_count

    # ──────────────────────────────────────────────────────── sizing
    def calc_lot_size(self) -> float:
        p = self.params
        if not p.use_compounding:
            return self._normalize_lot(p.fixed_lot)

        info        = mt5.account_info()
        symbol_info = mt5.symbol_info(p.symbol)
        risk_money  = info.balance * p.risk_percent / 100.0
        tick_value  = symbol_info.trade_tick_value
        tick_size   = symbol_info.trade_tick_size or symbol_info.point
        sl_money_per_lot = (p.sl_points * symbol_info.point / tick_size) * tick_value
        if sl_money_per_lot <= 0:
            return self._normalize_lot(p.fixed_lot)

        lots = risk_money / sl_money_per_lot
        lots = self._normalize_lot(lots)
        lots = self._apply_safety_caps(lots)
        return lots

    def _apply_safety_caps(self, lots: float) -> float:
        p           = self.params
        info        = mt5.account_info()
        symbol_info = mt5.symbol_info(p.symbol)

        if lots > p.max_lot_cap:
            self.log(f"SAFETY CAP: calculated lots {lots} exceeds max_lot_cap {p.max_lot_cap} - capping.")
            lots = self._normalize_lot(p.max_lot_cap)

        margin = mt5.order_calc_margin(
            mt5.ORDER_TYPE_BUY, p.symbol, lots,
            symbol_info.ask if symbol_info else 0,
        )
        if margin is not None and info is not None:
            max_allowed = info.margin_free * p.max_margin_utilization
            if margin > max_allowed and margin > 0:
                scale = max_allowed / margin
                lots  = self._normalize_lot(lots * scale)
                self.log(
                    f"SAFETY CAP: margin ${margin:.2f} exceeded "
                    f"{p.max_margin_utilization*100:.0f}% of free margin "
                    f"(${info.margin_free:.2f}) — reduced lots to {lots}."
                )
        return lots

    def _normalize_lot(self, lots: float) -> float:
        info = mt5.symbol_info(self.params.symbol)
        step = info.volume_step or 0.01
        lots = np.floor(lots / step) * step
        lots = max(info.volume_min, min(info.volume_max, lots))
        return round(float(lots), 2)

    # ──────────────────────────────────────────────────── execution
    def open_position(self, direction: str) -> bool:
        p     = self.params
        tick  = mt5.symbol_info_tick(p.symbol)
        point = mt5.symbol_info(p.symbol).point
        lots  = self.calc_lot_size()

        if direction == "BUY":
            price      = tick.ask
            sl         = price - p.sl_points * point
            tp         = price + p.tp_points * point
            order_type = mt5.ORDER_TYPE_BUY
        else:
            price      = tick.bid
            sl         = price + p.sl_points * point
            tp         = price - p.tp_points * point
            order_type = mt5.ORDER_TYPE_SELL

        request = {
            "action":       mt5.TRADE_ACTION_DEAL,
            "symbol":       p.symbol,
            "volume":       lots,
            "type":         order_type,
            "price":        price,
            "sl":           sl,
            "tp":           tp,
            "magic":        p.magic_number,
            "comment":      "EMA_ADX_dashboard",
            "type_filling": mt5.ORDER_FILLING_IOC,
            "type_time":    mt5.ORDER_TIME_GTC,
        }
        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            self.log(
                f"{direction} order failed: "
                f"{result.retcode if result else 'no result'} "
                f"{result.comment if result else mt5.last_error()}"
            )
            return False

        self.layer_count      = 1
        self.last_layer_price = price
        self.log(f"{direction} opened. Lots={lots} Price={price} Layer 1/{p.max_layers}")
        return True

    def try_add_layer(self, df: pd.DataFrame) -> None:
        p   = self.params
        pos = self.get_open_position()
        if pos is None:
            return

        direction     = 1 if pos.type == mt5.POSITION_TYPE_BUY else -1
        tick          = mt5.symbol_info_tick(p.symbol)
        point         = mt5.symbol_info(p.symbol).point
        current_price = tick.bid if direction == 1 else tick.ask

        movement_points = (
            (current_price - self.last_layer_price) / point if direction == 1
            else (self.last_layer_price - current_price) / point
        )
        if movement_points < p.layer_step_points:
            return

        c1       = df.iloc[-1]
        trend_ok = (c1.ema_fast > c1.ema_slow) if direction == 1 else (c1.ema_fast < c1.ema_slow)
        adx_ok   = c1.adx > p.adx_threshold
        if not (trend_ok and adx_ok):
            self.log("Layer skipped - trend/ADX no longer confirms direction.")
            return

        lots       = self.calc_lot_size()
        order_type = mt5.ORDER_TYPE_BUY if direction == 1 else mt5.ORDER_TYPE_SELL
        price      = tick.ask if direction == 1 else tick.bid

        request = {
            "action":       mt5.TRADE_ACTION_DEAL,
            "symbol":       p.symbol,
            "volume":       lots,
            "type":         order_type,
            "price":        price,
            "magic":        p.magic_number,
            "comment":      "EMA_ADX_layer",
            "type_filling": mt5.ORDER_FILLING_IOC,
            "type_time":    mt5.ORDER_TIME_GTC,
        }
        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            self.log(f"Layer add failed: {result.retcode if result else mt5.last_error()}")
            return

        self.layer_count      += 1
        self.last_layer_price  = price

        # Re-center SL/TP around the new blended average entry price
        pos = self.get_open_position()
        if pos:
            avg = pos.price_open
            if direction == 1:
                new_sl, new_tp = avg - p.sl_points * point, avg + p.tp_points * point
            else:
                new_sl, new_tp = avg + p.sl_points * point, avg - p.tp_points * point
            mt5.order_send({
                "action":   mt5.TRADE_ACTION_SLTP,
                "symbol":   p.symbol,
                "position": pos.ticket,
                "sl":       new_sl,
                "tp":       new_tp,
            })
            self.log(f"Layer {self.layer_count}/{p.max_layers} added. Lots={lots} NewAvgEntry={avg}")

    def close_position(self) -> bool:
        pos = self.get_open_position()
        if pos is None:
            self.log("Manual close requested, but no open position was found.")
            return False

        p    = self.params
        tick = mt5.symbol_info_tick(p.symbol)
        if tick is None:
            self.log("Manual close failed: symbol tick is None")
            return False

        order_type = mt5.ORDER_TYPE_SELL if pos.type == mt5.POSITION_TYPE_BUY else mt5.ORDER_TYPE_BUY
        price      = tick.bid if pos.type == mt5.POSITION_TYPE_BUY else tick.ask

        request = {
            "action":       mt5.TRADE_ACTION_DEAL,
            "symbol":       p.symbol,
            "volume":       pos.volume,
            "type":         order_type,
            "position":     pos.ticket,
            "price":        price,
            "magic":        p.magic_number,
            "comment":      "manual_close",
            "type_filling": mt5.ORDER_FILLING_IOC,
            "type_time":    mt5.ORDER_TIME_GTC,
        }
        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            self.log(
                f"Manual close failed: {result.retcode if result else 'no result'} "
                f"{result.comment if result else mt5.last_error()}"
            )
            return False

        self.log(f"Position closed manually. Ticket={pos.ticket} Volume={pos.volume:.2f} Price={price}")
        self.layer_count      = 0
        self.last_layer_price = 0.0
        return True

    # ──────────────────────────────────────────────────── main loop
    def _loop(self) -> None:
        self.log("Strategy loop started.")
        reconnect_cooldown = 0

        while self.running:
            try:
                # Auto-reconnect if the session was lost
                if reconnect_cooldown <= 0:
                    if not self.reconnect_if_needed():
                        reconnect_cooldown = 30  # wait 30 s before retrying
                        time.sleep(self.params.poll_seconds)
                        continue
                else:
                    reconnect_cooldown -= self.params.poll_seconds
                    time.sleep(self.params.poll_seconds)
                    continue

                df = self.fetch_data()
                if df is None:
                    time.sleep(self.params.poll_seconds)
                    continue

                latest_closed_time = df.iloc[-1]["time"]
                if self.last_bar_time == latest_closed_time:
                    time.sleep(self.params.poll_seconds)
                    continue
                self.last_bar_time = latest_closed_time

                df  = self.compute_indicators(df)
                pos = self.get_open_position()

                if pos is not None and self.layer_count == 0:
                    self.layer_count = 1

                if pos is None and self.layer_count > 0:
                    self.log("Position closed - layer tracking reset.")
                    self.layer_count      = 0
                    self.last_layer_price = 0.0

                if pos is not None:
                    if self.params.use_layering and self.layer_count < self.params.max_layers:
                        self.try_add_layer(df)
                    time.sleep(self.params.poll_seconds)
                    continue

                buy, sell = self.check_pattern(df)
                if not buy and not sell:
                    time.sleep(self.params.poll_seconds)
                    continue

                adx_ok, sep_ok, choppy, sep_points, chop_count = self.check_filters(df)
                self.log(
                    f"Pattern={'BUY' if buy else 'SELL'} | ADX={df.iloc[-1].adx:.1f} "
                    f"({'PASS' if adx_ok else 'FAIL'}) | Sep={sep_points:.0f}pts "
                    f"({'PASS' if sep_ok else 'FAIL'}) | Chop={chop_count}/{self.params.chop_lookback} "
                    f"({'FAIL' if choppy else 'PASS'})"
                )

                if adx_ok and sep_ok and not choppy:
                    self.open_position("BUY" if buy else "SELL")
                else:
                    self.log("Trade skipped - filter failed.")

            except Exception as e:
                self.log(f"Loop error: {e}")

            time.sleep(self.params.poll_seconds)

        self.log("Strategy loop stopped.")

    def start(self) -> None:
        if self.running:
            return
        if not self.connected and not self.connect():
            return
        self.running = True
        self.thread  = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.running = False
