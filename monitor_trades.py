import os
import time
import sys
from datetime import datetime
import MetaTrader5 as mt5

MAGIC_NUMBER = 990021
SYMBOL = "XAUUSD"
TALLY_FILE = "trade_tally.md"

def log_to_console(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}")
    sys.stdout.flush()

def init_tally_file():
    if os.path.exists(TALLY_FILE):
        return
    with open(TALLY_FILE, "w") as f:
        f.write("# Strategy Trade Tally & Verification Log\n\n")
        f.write("This file tracks the live trading cycles of the XAUUSD EMA/ADX strategy engine in real-time.\n\n")
        f.write("## Summary Tally\n")
        f.write("- **Total Trades:** 0\n")
        f.write("- **Wins:** 0\n")
        f.write("- **Losses:** 0\n")
        f.write("- **Net Profit:** $0.00\n\n")
        f.write("## Trade History\n")
        f.write("| Trade # | Ticket | Type | Open Time | Close Time | Lots | Open Price | Close Price | SL | TP | Profit/Loss | Outcome |\n")
        f.write("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n")
    log_to_console(f"Initialized {TALLY_FILE}")

def read_summary():
    if not os.path.exists(TALLY_FILE):
        return 0, 0, 0, 0.0
    total, wins, losses, net_profit = 0, 0, 0, 0.0
    with open(TALLY_FILE, "r") as f:
        for line in f:
            if "Total Trades:" in line:
                total = int(line.split("**")[-2].strip())
            elif "Wins:" in line:
                wins = int(line.split("**")[-2].strip())
            elif "Losses:" in line:
                losses = int(line.split("**")[-2].strip())
            elif "Net Profit:" in line:
                net_str = line.split("**")[-2].strip().replace("$", "").replace(",", "")
                net_profit = float(net_str)
    return total, wins, losses, net_profit

def update_tally_file(trade_num, ticket, order_type, open_time_str, close_time_str, lots, open_price, close_price, sl, tp, profit):
    total, wins, losses, net_profit = read_summary()
    
    total += 1
    if profit > 0:
        wins += 1
        outcome = "WIN"
    else:
        losses += 1
        outcome = "LOSS"
    net_profit += profit

    # Re-write the file with the updated summary and the new trade appended
    lines = []
    history_started = False
    with open(TALLY_FILE, "r") as f:
        for line in f:
            if "## Summary Tally" in line:
                lines.append(line)
                lines.append(f"- **Total Trades:** {total}\n")
                lines.append(f"- **Wins:** {wins}\n")
                lines.append(f"- **Losses:** {losses}\n")
                lines.append(f"- **Net Profit:** ${net_profit:.2f}\n")
                # Skip the next 4 lines of old summary
                next(f); next(f); next(f); next(f)
                continue
            lines.append(line)

    new_row = f"| {total} | {ticket} | {order_type} | {open_time_str} | {close_time_str} | {lots:.2f} | {open_price:.2f} | {close_price:.2f} | {sl:.2f} | {tp:.2f} | ${profit:.2f} | {outcome} |\n"
    lines.append(new_row)

    with open(TALLY_FILE, "w") as f:
        f.writelines(lines)
    log_to_console(f"Logged closed trade #{total} (Ticket: {ticket}, Profit: ${profit:.2f}) to {TALLY_FILE}")

def main():
    log_to_console("Starting MT5 Trade Monitor...")
    if not mt5.initialize():
        log_to_console("MT5 initialization failed!")
        sys.exit(1)
        
    init_tally_file()
    
    active_position = None
    log_to_console("Polling for trade activity...")

    while True:
        try:
            positions = mt5.positions_get(symbol=SYMBOL)
            strat_pos = None
            if positions:
                for pos in positions:
                    if pos.magic == MAGIC_NUMBER:
                        strat_pos = pos
                        break
            
            if strat_pos is not None:
                # We have an active position from our strategy
                if active_position is None or active_position['ticket'] != strat_pos.ticket:
                    # New position opened
                    type_str = "BUY" if strat_pos.type == mt5.POSITION_TYPE_BUY else "SELL"
                    open_time = datetime.fromtimestamp(strat_pos.time).strftime('%Y-%m-%d %H:%M:%S')
                    active_position = {
                        'ticket': strat_pos.ticket,
                        'type': type_str,
                        'open_time': open_time,
                        'open_price': strat_pos.price_open,
                        'lots': strat_pos.volume,
                        'sl': strat_pos.sl,
                        'tp': strat_pos.tp
                    }
                    log_to_console(f"New position detected: {type_str} {strat_pos.volume} lots at {strat_pos.price_open:.2f} (Ticket: {strat_pos.ticket})")
                else:
                    # Track layering/updates
                    if strat_pos.volume != active_position['lots']:
                        log_to_console(f"Position volume updated: {active_position['lots']} lots -> {strat_pos.volume} lots (Layering triggered)")
                        active_position['lots'] = strat_pos.volume
                        active_position['open_price'] = strat_pos.price_open  # average open price changes
                        active_position['sl'] = strat_pos.sl
                        active_position['tp'] = strat_pos.tp
            else:
                # No active position from our strategy
                if active_position is not None:
                    # The tracked position just closed!
                    log_to_console(f"Position {active_position['ticket']} disappeared from active pool. Querying history...")
                    time.sleep(2)  # Wait briefly for history database update
                    
                    # Fetch deals from history
                    history_deals = mt5.history_deals_get(position=active_position['ticket'])
                    if history_deals:
                        # Find the closing deal (entry == DEAL_ENTRY_OUT)
                        close_deal = None
                        total_profit = 0.0
                        close_time_ts = 0
                        close_price = 0.0
                        
                        for deal in history_deals:
                            # Sum up profits, commissions, swaps
                            total_profit += deal.profit + deal.commission + deal.swap
                            if deal.entry == 1:  # DEAL_ENTRY_OUT
                                close_deal = deal
                                close_price = deal.price
                                close_time_ts = deal.time
                        
                        if close_deal is None and len(history_deals) > 0:
                            # Fallback if entry flag is not set as expected
                            close_deal = history_deals[-1]
                            close_price = close_deal.price
                            close_time_ts = close_deal.time

                        close_time_str = datetime.fromtimestamp(close_time_ts).strftime('%Y-%m-%d %H:%M:%S') if close_time_ts > 0 else datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                        
                        update_tally_file(
                            trade_num=0, # Auto-incremented inside update_tally_file
                            ticket=active_position['ticket'],
                            order_type=active_position['type'],
                            open_time_str=active_position['open_time'],
                            close_time_str=close_time_str,
                            lots=active_position['lots'],
                            open_price=active_position['open_price'],
                            close_price=close_price,
                            sl=active_position['sl'],
                            tp=active_position['tp'],
                            profit=total_profit
                        )
                    else:
                        log_to_console(f"Could not find deals for position {active_position['ticket']} in history.")
                    
                    active_position = None
            
        except Exception as e:
            log_to_console(f"Error in monitor loop: {e}")
            
        time.sleep(2)

if __name__ == "__main__":
    main()
