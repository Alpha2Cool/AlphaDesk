# -*- coding: utf-8 -*-
"""模拟交易引擎：按真实交易制度（T+1 / T+0、交收、税费、滑点）做无未来函数的逐日回测。

设计要点
--------
1. **只用已发生的数据**：第 i 日收盘后计算信号，第 i+1 日开盘成交；指标全部是后向窗口
   （SMA / EMA / RSI / 分位 / 回撤），不存在“用了当天收盘价却在当天开盘买入”的偷价。
2. **交易制度按市场区分**：
   - A 股（以跟踪指数的 ETF 为标的）：T+1，当日买入次日才能卖；佣金双边 0.025%，ETF 免印花税；
   - 港股：T+0 可当日回转，T+2 交收；印花税 0.1% 双边 + 征费/交易费；
   - 美股：T+0，T+1 交收（2024-05-28 起）；零佣金，卖出收 SEC 费。
3. **同一套策略跑所有指数**，费用与滑点按市场扣，输出逐年、逐月收益与基准（买入持有）对比。
"""
import datetime
import json
import math
import os
import statistics

from . import indicators, registry, store

# ---------------------------------------------------------------- 交易制度
MARKET_RULES = {
    "A股": {
        "market": "A股",
        "vehicle": "跟踪该指数的场内 ETF（如 510300 / 159915）",
        "t_plus": 1,                 # 当日买入，次一交易日才能卖出
        "settle": "T+1 交收（卖出资金当日可用于买入，T+1 可提取）",
        "price_limit": "ETF ±10%（指数本身无涨跌停限制）",
        "commission": 0.00025,       # 双边
        "stamp_sell": 0.0,           # ETF 免印花税；股票口径为 0.05%
        "extra": 0.0,
        "slippage": 0.0005,
        "note": "不含最低 5 元佣金；不含融资融券",
    },
    "港股": {
        "market": "港股",
        "vehicle": "跟踪该指数的 ETF / 盈富基金类产品",
        "t_plus": 0,                 # T+0 可当日回转
        "settle": "T+2 交收（券商额度内可即时再买入）",
        "price_limit": "无涨跌停",
        "commission": 0.0003,
        "stamp_sell": 0.001,         # 2023-11-17 起双边 0.1%
        "extra": 0.0000835,          # 交易征费 0.0027% + 交易费 0.00565%
        "slippage": 0.0006,
        "note": "不含中央结算费（最低 2 港元 / 最高 100 港元）",
    },
    "美股": {
        "market": "美股",
        "vehicle": "跟踪该指数的 ETF（SPY / QQQ / DIA）",
        "t_plus": 0,                 # T+0 日内可平
        "settle": "T+1 交收（2024-05-28 起由 T+2 改为 T+1）",
        "price_limit": "无涨跌停（有个股熔断，指数 ETF 不适用）",
        "commission": 0.0,
        "stamp_sell": 0.0000278,     # SEC fee，仅卖出
        "extra": 0.0,
        "slippage": 0.0004,
        "note": "零佣金券商；不含监管合规费（FINRA TAF，按笔极小额）",
    },
}

# ---------------------------------------------------------------- 策略参数
DEFAULTS = {
    "entry_score": 62.0,
    "exit_score": 46.0,
    "stop_atr": 2.5,          # 入场后最高收盘价回撤 2.5×ATR 止损
    "cooldown": 3,            # 止损后冷静 3 个交易日
    "capital": 1_000_000.0,
    "benchmark": True,
}


# ---------------------------------------------------------------- 指标阵列
def _ratio(flags):
    vals = [x for x in flags if x is not None]
    return (sum(vals) / len(vals)) if vals else 0.5


def signal_path(d, warm=260):
    """按 analysis._score 同口径（去掉了跨资产/宽度两维）逐日算分，全部因果。"""
    c = d["close"]
    ind = d["ind"]
    o, h, l = d["open"], d["high"], d["low"]
    v = d["volume"]
    out = [None] * len(c)
    for i in range(len(c)):
        if i < warm or ind["ma250"][i] is None:
            continue
        s = {}
        s["trend"] = _ratio([
            c[i] > ind["ma20"][i] if ind["ma20"][i] else None,
            ind["ma20"][i] > ind["ma60"][i] if ind["ma20"][i] and ind["ma60"][i] else None,
            ind["ma60"][i] > ind["ma120"][i] if ind["ma60"][i] and ind["ma120"][i] else None,
            c[i] > ind["ma250"][i] if ind["ma250"][i] else None,
        ])
        mom = []
        if ind["hist"][i] is not None:
            mom.append(1.0 if ind["hist"][i] > 0 else 0.0)
        if ind["dif"][i] is not None:
            mom.append(1.0 if ind["dif"][i] > 0 else 0.35)
        if ind["rsi14"][i] is not None:
            r = ind["rsi14"][i]
            mom.append(1.0 if 50 <= r <= 68 else (0.75 if 45 <= r < 50 or 68 < r <= 75 else 0.25))
        if ind["mom20"][i] is not None:
            mom.append(0.8 if ind["mom20"][i] > 0 else 0.2)
        if ind["mom60"][i] is not None:
            mom.append(0.8 if ind["mom60"][i] > 0 else 0.2)
        s["momentum"] = sum(mom) / len(mom) if mom else 0.5

        pos = []
        if ind["rank250"][i] is not None:
            r = ind["rank250"][i]
            pos.append(1.0 if 35 <= r <= 80 else (0.7 if 20 <= r < 35 or 80 < r <= 92 else 0.25))
        if ind["dd60"][i] is not None:
            dd = ind["dd60"][i]
            pos.append(1.0 if dd < 5 else (0.7 if dd < 12 else 0.3))
        if ind["pct_b"][i] is not None:
            b = ind["pct_b"][i]
            pos.append(1.0 if 20 <= b <= 95 else 0.45)
        s["position"] = sum(pos) / len(pos) if pos else 0.5

        risk = []
        if ind["vol20"][i] is not None:
            x = ind["vol20"][i]
            risk.append(1.0 if x < 22 else (0.65 if x < 32 else 0.25))
        if ind["atr14"][i] and c[i]:
            ap = ind["atr14"][i] / c[i] * 100
            risk.append(1.0 if ap < 2 else (0.6 if ap < 3.2 else 0.3))
        s["risk"] = sum(risk) / len(risk) if risk else 0.5

        flow = []
        vr = (v[i] / ind["volma20"][i]) if ind["volma20"][i] else None
        flow.append(1.0 if (vr or 1) > 1.05 else 0.55)
        s["flow"] = sum(flow) / len(flow)

        w = {"trend": 0.24, "momentum": 0.22, "position": 0.14, "risk": 0.09, "flow": 0.06}
        out[i] = sum(s[k] * w[k] for k in w) / sum(w.values()) * 100
    return out


# ---------------------------------------------------------------- 单指数回测
def _year(datestr):
    return int(datestr[:4])


def simulate(code, start_date, end_date=None, params=None):
    """对单个指数按市场制度逐日模拟；返回权益曲线、成交明细与统计。"""
    p = dict(DEFAULTS)
    if params:
        p.update(params)
    meta = registry.BY_CODE[code]
    rules = MARKET_RULES[meta["market"]]
    bars = store.get_bars(code)
    if not bars:
        raise RuntimeError(f"{code} 无本地数据")
    d = indicators.compute(bars)
    dates, o, h, l, c = d["dates"], d["open"], d["high"], d["low"], d["close"]
    atr, ma60, ma120 = d["ind"]["atr14"], d["ind"]["ma60"], d["ind"]["ma120"]
    scores = signal_path(d)

    idx = next((i for i, x in enumerate(dates) if x >= start_date), None)
    if idx is None:
        raise RuntimeError(f"{code} 起始日 {start_date} 超出数据范围")
    last_i = len(dates) - 1
    if end_date:
        last_i = max(i for i, x in enumerate(dates) if x <= end_date)

    cash = float(p["capital"])
    units = 0.0
    entry_i = None
    entry_px = 0.0
    peak = 0.0
    stop = None
    pending = None          # ('buy'|'sell', reason)
    cooldown_until = -1
    equity, trades = [], []
    slip = rules["slippage"]

    def buy_fee(amount):
        return amount * (rules["commission"] + rules["extra"])

    def sell_fee(amount):
        return amount * (rules["commission"] + rules["extra"] + rules["stamp_sell"])

    for i in range(idx, last_i + 1):
        # ---- 1) 开盘执行上一日收盘的委托
        if pending:
            kind, reason = pending
            done = True
            if kind == "buy" and units == 0:
                px = o[i] * (1 + slip)
                gross = cash
                fee = buy_fee(gross)
                units = (gross - fee) / px
                cash = 0.0
                entry_i, entry_px, peak = i, px, px
                stop = px - p["stop_atr"] * (atr[i - 1] or atr[i] or 0)
            elif kind == "sell" and units > 0:
                can = rules["t_plus"] == 0 or i > entry_i
                if can:
                    px = o[i] * (1 - slip)
                    gross = units * px
                    cash = gross - sell_fee(gross)
                    trades.append(_trade(dates, i, entry_i, entry_px, px, reason,
                                         gross / (units * entry_px) - 1))
                    units, entry_i, stop = 0.0, None, None
                else:
                    pending = ("sell", "T+1 当日买入不可卖，顺延")
                    done = False
            if done:
                pending = None

        # ---- 2) 盘中跟踪止损（用昨日为止的峰值与 ATR，避免用到当日未来信息）
        if units > 0 and entry_i is not None and (i > entry_i or rules["t_plus"] == 0):
            prev_atr = atr[i - 1] if i else None
            if prev_atr:
                stop = max(stop or 0, peak - p["stop_atr"] * prev_atr)
            if stop and l[i] <= stop:
                can = rules["t_plus"] == 0 or i > entry_i
                if can:
                    px = min(o[i], stop) * (1 - slip)
                    gross = units * px
                    cash = gross - sell_fee(gross)
                    trades.append(_trade(dates, i, entry_i, entry_px, px, "止损", gross / (units * entry_px) - 1))
                    units, entry_i, stop = 0.0, None, None
                    cooldown_until = i + p["cooldown"]
                else:
                    pending = ("sell", "T+1 限制，止损顺延到次日开盘")

        # ---- 3) 收盘记账
        equity.append({"date": dates[i], "equity": cash + units * c[i],
                       "close": c[i], "holding": units > 0})
        if units > 0:
            peak = max(peak, c[i])

        # ---- 4) 收盘后出信号，次日开盘执行
        if i == last_i or i < cooldown_until:
            continue
        sc = scores[i]
        if sc is None:
            continue
        if units > 0 and entry_i is not None:
            if sc <= p["exit_score"] or (ma60[i] and c[i] < ma60[i] * 0.97):
                pending = ("sell", f"评分 {sc:.0f} 走弱" if sc <= p["exit_score"] else "跌破 MA60")
        elif units == 0 and pending is None:
            if sc >= p["entry_score"] and ma120[i] and c[i] > ma120[i]:
                pending = ("buy", f"评分 {sc:.0f} 转强")

    # 收尾：最后一个交易日按收盘价强制平仓（只影响费用，不影响市值）
    if units > 0:
        px = c[last_i] * (1 - slip)
        gross = units * px
        cash = gross - sell_fee(gross)
        trades.append(_trade(dates, last_i, entry_i, entry_px, px, "回测结束平仓",
                             gross / (units * entry_px) - 1))
        units = 0.0
        equity[-1]["equity"] = cash
        equity[-1]["holding"] = False

    # 基准：同一窗口买入持有
    bench = []
    if p["benchmark"]:
        b_cash = float(p["capital"])
        b_px = o[idx] * (1 + slip)
        b_units = (b_cash - buy_fee(b_cash)) / b_px
        for i in range(idx, last_i + 1):
            bench.append({"date": dates[i], "equity": b_units * c[i], "close": c[i]})

    stats = _stats(equity, trades, p["capital"])
    bstats = _stats(bench, [], p["capital"]) if bench else None
    return {
        "code": code, "name": meta["name"], "market": meta["market"],
        "start": dates[idx], "end": dates[last_i], "bars": last_i - idx + 1,
        "rules": rules, "params": p,
        "equity": equity, "benchmark": bench,
        "trades": trades, "stats": stats, "bench_stats": bstats,
        "yearly": _period_returns(equity, "year"),
        "monthly": _period_returns(equity, "month"),
        "bench_yearly": _period_returns(bench, "year") if bench else [],
        "bench_monthly": _period_returns(bench, "month") if bench else [],
        "score_last": scores[last_i],
    }


def _trade(dates, exit_i, entry_i, entry_px, exit_px, reason, ret):
    return {"entry": dates[entry_i], "exit": dates[exit_i], "entry_px": round(entry_px, 4),
            "exit_px": round(exit_px, 4), "days": exit_i - entry_i,
            "ret": round(ret * 100, 3), "reason": reason}


def _stats(eq, trades, capital):
    if not eq:
        return {}
    start_v, end_v = capital, eq[-1]["equity"]
    total = end_v / start_v - 1
    days = len(eq)
    years = days / 252.0
    cagr = (end_v / start_v) ** (1 / years) - 1 if years > 0 and end_v > 0 else 0.0
    rets = []
    for i in range(1, len(eq)):
        prev = eq[i - 1]["equity"]
        rets.append(eq[i]["equity"] / prev - 1 if prev else 0.0)
    vol = statistics.pstdev(rets) * math.sqrt(252) if len(rets) > 1 else 0.0
    sharpe = (statistics.mean(rets) / statistics.pstdev(rets) * math.sqrt(252)) if len(rets) > 1 and statistics.pstdev(rets) else 0.0
    peak, mdd = -1e18, 0.0
    for row in eq:
        peak = max(peak, row["equity"])
        mdd = max(mdd, 1 - row["equity"] / peak if peak else 0)
    wins = [t for t in trades if t["ret"] > 0]
    losses = [t for t in trades if t["ret"] <= 0]
    win_rate = len(wins) / len(trades) if trades else 0.0
    avg_win = statistics.mean([t["ret"] for t in wins]) if wins else 0.0
    avg_loss = statistics.mean([t["ret"] for t in losses]) if losses else 0.0
    pf = (sum(t["ret"] for t in wins) / abs(sum(t["ret"] for t in losses))) if losses and sum(t["ret"] for t in losses) else None
    exposure = sum(1 for x in eq if x.get("holding")) / len(eq)
    return {
        "total": round(total * 100, 2), "cagr": round(cagr * 100, 2),
        "vol": round(vol * 100, 2), "sharpe": round(sharpe, 2),
        "mdd": round(mdd * 100, 2),
        "calmar": round(cagr / mdd, 2) if mdd else None,
        "trades": len(trades), "win_rate": round(win_rate * 100, 1),
        "avg_win": round(avg_win, 2), "avg_loss": round(avg_loss, 2),
        "profit_factor": round(pf, 2) if pf else None,
        "exposure": round(exposure * 100, 1),
        "final": round(end_v, 0), "days": days,
    }


def _period_returns(eq, kind):
    """按年 / 按月切段，收益 = 段末权益 / 段初权益 - 1（首段用初始资金）。"""
    if not eq:
        return []
    key = (lambda s: s[:4]) if kind == "year" else (lambda s: s[:7])
    out, prev = [], eq[0]["equity"]
    cur, cur_end = key(eq[0]["date"]), eq[0]["equity"]
    for row in eq[1:]:
        k = key(row["date"])
        if k != cur:
            out.append({"period": cur, "ret": round((cur_end / prev - 1) * 100, 2)})
            prev = cur_end
            cur = k
        cur_end = row["equity"]
    out.append({"period": cur, "ret": round((cur_end / prev - 1) * 100, 2)})
    return out


# ---------------------------------------------------------------- 批量运行
def _shift_years(datestr, years):
    y = int(datestr[:4]) - years
    md = datestr[5:]
    try:
        return datetime.date.fromisoformat(f"{y}-{md}")
    except ValueError:      # 2 月 29 日
        return datetime.date.fromisoformat(f"{y}-{md}") - datetime.timedelta(days=1)


def run_window(window_years, params=None, codes=None, end_date=None):
    """用最近 window_years 年做交易窗口；指标仍用更早历史暖机，不偷未来。"""
    codes = codes or [i["code"] for i in registry.INDICES]
    result = {"window_years": window_years, "generated": store._now(), "items": []}
    for code in codes:
        bars = store.get_bars(code)
        if not bars:
            continue
        end = end_date or bars[-1]["date"]
        start = _shift_years(end, window_years).isoformat()
        try:
            r = simulate(code, start, end, params)
        except Exception as e:
            result["items"].append({"code": code, "name": registry.BY_CODE[code]["name"],
                                    "market": registry.BY_CODE[code]["market"], "error": str(e)})
            continue
        result["items"].append(r)
    return result


def save_json(payload, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1, default=str)
    return path


# ---------------------------------------------------------------- 未来函数审计
def audit_no_lookahead(code, checks=12):
    """把历史截断到第 i 日重算指标，与全量数据在第 i 日的读数逐项对比。

    只要存在任何“未来信息泄漏”，两者就会分叉；这是对因果性的自动体检。
    """
    bars = store.get_bars(code)
    full = indicators.compute(bars)
    scores_full = signal_path(full)
    n = len(bars)
    step = max(1, (n - 300) // checks)
    diffs, checked = [], 0
    for i in range(300, n, step):
        part = indicators.compute(bars[:i + 1])
        j = len(part["close"]) - 1
        for key in ("ma20", "ma60", "rsi14", "atr14", "rank250", "mom60"):
            a, b = full["ind"][key][i], part["ind"][key][j]
            if a is None and b is None:
                continue
            if a is None or b is None or abs(a - b) > max(1e-6, abs(a) * 1e-6):
                diffs.append({"date": bars[i]["date"], "field": key, "full": a, "cut": b})
        sc_full, sc_cut = scores_full[i], signal_path(part)[j]
        if sc_full is None and sc_cut is None:
            pass
        elif sc_full is None or sc_cut is None or abs(sc_full - sc_cut) > 1e-6:
            diffs.append({"date": bars[i]["date"], "field": "score", "full": sc_full, "cut": sc_cut})
        checked += 1
    return {"code": code, "checked_days": checked, "diffs": diffs[:10], "ok": not diffs}

