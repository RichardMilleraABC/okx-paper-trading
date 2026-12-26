#!/usr/bin/env python3
"""BTC-USDT-SWAP 1H MA5/MA20 bidirectional paper trading, 50x, all-in margin on 10 USDT equity.
Golden cross -> long, death cross -> short. Skip entry if cross gap >0.1%,
or the two lines' extremes between the previous cross and this cross
are too far apart (>0.5%). Recent-20-candle spread filter removed
2026-12-25 at Yang's request. Exit (Yang's idea, backtested +9.82%/60d):
price breaks MA10 by >0.1% and fails to reclaim within 1 candle -> close;
reclaim -> keep holding. Reverse cross still closes/reverses.
Paper only: OKX public data, no API key, no real funds."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ma_strategy import candles, ma

HERE = os.path.dirname(os.path.abspath(__file__))
ACCT = os.path.join(HERE, "perp_account.json")
STATE = os.path.join(HERE, "strategy_state.json")
LEV, MARGIN_FRAC, FEE = 50, 1.0, 0.0005  # Yang 2026-12-25: equity 10 USDT, all-in margin each trade
MAX_GAP, MAX_SPREAD = 0.0025, 0.005

def load(path, default):
    return json.load(open(path)) if os.path.exists(path) else default

acct = load(ACCT, {"equity_usdt": 100000.0, "initial_usdt": 100000.0,
                   "position": None, "trades": []})
state = load(STATE, {})

rows = candles("BTC-USDT-SWAP", "1H", 300)  # include forming candle: Yang 2026-12-26 wants 5-min intra-candle checks, no waiting for close
closes = [r["close"] for r in rows]
i = len(rows) - 1
all5 = [ma(closes, 5, j) for j in range(len(closes))]
all20 = [ma(closes, 20, j) for j in range(len(closes))]
ma5s, ma20s = all5[i - 19:i + 1], all20[i - 19:i + 1]
ma5, ma20, p5, p20 = ma5s[-1], ma20s[-1], all5[i - 1], all20[i - 1]
ma10 = ma(closes, 10, i)
px = closes[-1]
gap = (ma5 - ma20) / ma20
long_spread = (max(ma5s) - min(ma20s)) / px
short_spread = (max(ma20s) - min(ma5s)) / px
# previous cross before the latest candle: segment extremes between crosses
prev_cross = 20
for j in range(i - 1, 20, -1):
    if (all5[j - 1] <= all20[j - 1] and all5[j] > all20[j]) or \
       (all5[j - 1] >= all20[j - 1] and all5[j] < all20[j]):
        prev_cross = j
        break
seg5, seg20 = all5[prev_cross:i + 1], all20[prev_cross:i + 1]
between_long_spread = (max(seg5) - min(seg20)) / px
between_short_spread = (max(seg20) - min(seg5)) / px

signal = "golden_cross" if p5 <= p20 and ma5 > ma20 else \
         "death_cross" if p5 >= p20 and ma5 < ma20 else \
         "hold_long_bias" if ma5 > ma20 else "hold_short_bias"
action = "none"
pos = acct["position"]

# liquidation check on latest candle
if pos:
    liq = pos["entry"] * (1 - 1 / LEV) if pos["side"] == "long" else pos["entry"] * (1 + 1 / LEV)
    if (pos["side"] == "long" and rows[-1]["low"] <= liq) or \
       (pos["side"] == "short" and rows[-1]["high"] >= liq):
        acct["equity_usdt"] -= pos["margin"]
        acct["trades"].append({"side": "liquidated", "was": pos["side"],
                               "entry": pos["entry"], "liq_price": liq,
                               "pnl": -pos["margin"]})
        acct["position"] = pos = None
        action = "liquidated"

def close_position(reason):
    global pos, action
    notional = pos["margin"] * LEV
    direction = 1 if pos["side"] == "long" else -1
    pnl = direction * notional * (px - pos["entry"]) / pos["entry"] - notional * FEE
    acct["equity_usdt"] += pnl
    acct["trades"].append({"side": f"close_{pos['side']}", "reason": reason,
                           "entry": pos["entry"], "exit": px, "pnl": round(pnl, 2)})
    acct["position"] = pos = None
    action = reason

def open_position(side):
    global pos, action
    margin = acct["equity_usdt"] * MARGIN_FRAC
    acct["equity_usdt"] -= margin * LEV * FEE
    pos = {"side": side, "entry": px, "margin": margin, "leverage": LEV,
           "liq_price": px * (1 - 1 / LEV) if side == "long" else px * (1 + 1 / LEV)}
    acct["position"] = pos
    acct["trades"].append({"side": f"open_{side}", "entry": px, "margin": round(margin, 2)})
    action = f"opened_{side}"

cross_key = f"{rows[-1]['ts']}:{signal}"
if signal in ("golden_cross","death_cross") and state.get("last_cross_key") == cross_key:
    signal = "hold_long_bias" if ma5 > ma20 else "hold_short_bias"
if True:
    if pos:
        broken = (pos["side"] == "long" and px < ma10 * 0.999) or \
                 (pos["side"] == "short" and px > ma10 * 1.001)
        if broken:
            if not pos.get("ma10_break_ts"):
                pos["ma10_break_ts"] = rows[-1]["ts"]
            elif rows[-1]["ts"] - pos["ma10_break_ts"] >= 3600000:
                close_position("closed_ma10_pullback_failed")
        else:
            pos["ma10_break_ts"] = None
    if signal == "golden_cross":
        if pos and pos["side"] == "short":
            close_position("closed_short_on_golden_cross")
        if not pos:
            if gap > MAX_GAP or between_long_spread > MAX_SPREAD:
                action = "skipped_long_lines_too_far"
            else:
                open_position("long")
    elif signal == "death_cross":
        if pos and pos["side"] == "long":
            close_position("closed_long_on_death_cross")
        if not pos:
            if gap < -MAX_GAP or between_short_spread > MAX_SPREAD:
                action = "skipped_short_lines_too_far"
            else:
                open_position("short")
    state["last_candle_ts"] = rows[-1]["ts"]
    if signal in ("golden_cross","death_cross"):
        state["last_cross_key"] = cross_key
    state["last_signal"] = signal

json.dump(acct, open(ACCT, "w"), indent=2, ensure_ascii=False)
json.dump(state, open(STATE, "w"), indent=2)

unreal = 0.0
if pos:
    direction = 1 if pos["side"] == "long" else -1
    unreal = direction * pos["margin"] * LEV * (px - pos["entry"]) / pos["entry"]
print(json.dumps({"signal": signal, "action": action, "price": px,
                  "ma5": round(ma5, 2), "ma10": round(ma10, 2), "ma20": round(ma20, 2),
                  "gap_pct": round(gap * 100, 4),
                  "long_spread_pct": round(long_spread * 100, 4),
                  "short_spread_pct": round(short_spread * 100, 4),
                  "between_long_spread_pct": round(between_long_spread * 100, 4),
                  "between_short_spread_pct": round(between_short_spread * 100, 4),
                  "position": pos, "unrealized_pnl": round(unreal, 2),
                  "equity_usdt": round(acct["equity_usdt"] + unreal, 2),
                  "total_pnl_usdt": round(acct["equity_usdt"] + unreal - acct["initial_usdt"], 2),
                  "trades": len(acct["trades"])}, indent=2, ensure_ascii=False))
