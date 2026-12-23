#!/usr/bin/env python3
"""MA5/MA20 crossover strategy on OKX public candles: backtest + latest signal."""
import json, sys, urllib.request
from datetime import datetime, timezone

def candles(inst, bar, limit):
    url = f"https://www.okx.com/api/v5/market/candles?instId={inst}&bar={bar}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "okx-paper/1.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read())
    if data.get("code") != "0":
        raise SystemExit(data.get("msg"))
    rows = [{"ts": int(d[0]), "open": float(d[1]), "high": float(d[2]),
             "low": float(d[3]), "close": float(d[4]), "confirm": d[8]}
            for d in data["data"]]
    rows.reverse()  # oldest first
    return rows

def ma(vals, n, i):
    return sum(vals[i - n + 1:i + 1]) / n

def run(inst="BTC-USDT", bar="1D", limit=300, capital=100000.0, fee=0.001):
    rows = [r for r in candles(inst, bar, limit) if r["confirm"] == "1"]
    closes = [r["close"] for r in rows]
    cash, qty, trades = capital, 0.0, []
    for i in range(20, len(rows)):
        ma5, ma20 = ma(closes, 5, i), ma(closes, 20, i)
        p5, p20 = ma(closes, 5, i - 1), ma(closes, 20, i - 1)
        px = closes[i]
        date = datetime.fromtimestamp(rows[i]["ts"] / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M")
        if p5 <= p20 and ma5 > ma20 and qty == 0 and (ma5 - ma20) / ma20 <= 0.001:
            qty = cash * (1 - fee) / px
            trades.append({"date": date, "side": "buy", "price": px, "qty": qty})
            cash = 0.0
        elif p5 >= p20 and ma5 < ma20 and qty > 0:
            cash = qty * px * (1 - fee)
            trades.append({"date": date, "side": "sell", "price": px, "qty": qty})
            qty = 0.0
    equity = cash + qty * closes[-1]
    bh = capital * (1 - fee) / closes[20] * closes[-1]
    i = len(rows) - 1
    ma5, ma20 = ma(closes, 5, i), ma(closes, 20, i)
    p5, p20 = ma(closes, 5, i - 1), ma(closes, 20, i - 1)
    signal = "golden_cross_buy" if p5 <= p20 and ma5 > ma20 else \
             "death_cross_sell" if p5 >= p20 and ma5 < ma20 else \
             "hold_long" if ma5 > ma20 else "hold_flat"
    wins = 0; pairs = 0; buy_px = None
    for t in trades:
        if t["side"] == "buy": buy_px = t["price"]
        elif buy_px:
            pairs += 1; wins += t["price"] > buy_px; buy_px = None
    print(json.dumps({
        "inst": inst, "bar": bar, "candles": len(rows),
        "period": [datetime.fromtimestamp(rows[20]["ts"]/1000, timezone.utc).strftime("%Y-%m-%d"),
                   datetime.fromtimestamp(rows[-1]["ts"]/1000, timezone.utc).strftime("%Y-%m-%d")],
        "last_close": closes[-1], "ma5": round(ma5, 2), "ma20": round(ma20, 2),
        "latest_signal": signal, "in_position_at_end": qty > 0,
        "backtest": {"initial": capital, "final_equity": round(equity, 2),
                     "return_pct": round((equity / capital - 1) * 100, 2),
                     "buy_hold_equity": round(bh, 2),
                     "buy_hold_return_pct": round((bh / capital - 1) * 100, 2),
                     "trades": len(trades), "round_trips": pairs, "wins": wins},
        "recent_trades": trades[-6:]}, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    inst = sys.argv[1].upper() if len(sys.argv) > 1 else "BTC-USDT"
    bar = sys.argv[2] if len(sys.argv) > 2 else "1D"
    run(inst, bar)
