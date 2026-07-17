import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from mt5_strategy_engine import TradingEngine

engine = TradingEngine()
connected = engine.connect()
print('Logs:')
for line in engine.logs:
    try:
        print(line.encode('ascii', errors='replace').decode('ascii'))
    except Exception:
        pass

if connected:
    print('SUCCESS: Connected')
    try:
        print('Account info:', engine.get_account_status())
    except Exception as e:
        print('Error getting account status:', e)
else:
    print('FAILED: Connection failed')
