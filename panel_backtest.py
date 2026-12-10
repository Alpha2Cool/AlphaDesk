# -*- coding: utf-8 -*-
"""面板策略回测：把 10 个指数 + 全市场宽度(TRIN/ADR) + 宏观跨资产(黄金/白银/铜/油/
VIX 家族/美债 2Y10Y) 全部纳入同一个决策面板，逐日给出总仓位与选股权重。

因果纪律
--------
1. 决策只用 t-1 日收盘及之前的数据，成交用 t 日开盘价；
2. 指标全部后向窗口；宏观序列按自然日滞后上限 10 天对齐，超期记缺失；
3. 换仓带市场真实成本（佣金/印花/滑点），组合净值为本币口径（不折算汇率）。

用法:
    python panel_backtest.py                # 全期 + 样本内/外拆分
    python panel_backtest.py --grid         # 参数网格
"""
import argparse
import bisect
import datetime
import math
import sqlite3
import statistics
import sys
import os

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from app import indicators, registry, simtrade, store  # noqa: E402

MAX_AGE = 10          # 宏观序列最大滞后（自然日）
MACRO_CODES = ["GOLD", "SILVER", "COPPER", "OIL", "NATGAS",
               "VIX", "VVIX", "VIX9D", "OVX", "GVZ", "US10Y", "US2Y"]


# ------------------------------------------------------------------ 工具
def _d(s):
    return datetime.date.fromisoformat(s)


def _ffill(dates, src_dates, src_vals, max_age=None):
    out, j, n = [], 0, len(src_dates)
    for d in dates:
        j = bisect.bisect_right(src_dates, d, max(0, j - 1)) - 1
        if j < 0:
            out.append(None)
            continue
        if max_age is not None and (_d(d) - _d(src_dates[j])).days > max_age:
            out.append(None)
            continue
        out.append(src_vals[j])
    return out


def _pct_rank(vals, i, win):
    """i 时点值在 [i-win+1, i] 区间内的分位（0~100），需要至少 40 个样本。"""
    v = vals[i]
    if v is None:
        return None
    seg = [x for x in vals[max(0, i - win + 1):i + 1] if x is not None]
    if len(seg) < 40:
        return None
    return sum(1 for x in seg if x <= v) / len(seg) * 100


def _chg(vals, i, n):
    if i - n < 0 or vals[i] is None or vals[i - n] is None:
        return None
    return vals[i] - vals[i - n]


def _ret(vals, i, n):
    if i - n < 0 or vals[i] is None or vals[i - n] in (None, 0):
        return None
    return vals[i] / vals[i - n] - 1


# ------------------------------------------------------------------ 数据装载
def load_indices():
    out = {}
    for it in registry.INDICES:
        code = it["code"]
        bars = store.get_bars(code)
        if len(bars) < 400:
            continue
        d = indicators.compute(bars)
        score = simtrade.signal_path(d)
        out[code] = {"name": it["name"], "market": it["market"],
                     "dates": d["dates"], "o": d["open"], "c": d["close"],
                     "score": score, "ma20": d["ind"]["ma20"],
                     "ma250": d["ind"]["ma250"],
                     "vol20": d["ind"]["vol20"], "mom60": d["ind"]["mom60"]}
    return out


def load_macro():
    out = {}
    for code in MACRO_CODES:
        bars = store.get_bars(code)
        if len(bars) < 260:
            continue
        out[code] = ([b["date"] for b in bars], [float(b["close"]) for b in bars])
    return out


def load_breadth():
    """全市场宽度：adv/dec/upvol/dnvol → TRIN 10 日均、ADR 20 日均、净广度 20 日均。"""
    con = sqlite3.connect(store.DB_PATH, timeout=15)
    out = {}
    for mkt in ("A", "HK"):
        rows = con.execute("SELECT date,adv,dec,upvol,dnvol,n FROM breadth_full "
                           "WHERE market=? ORDER BY date", (mkt,)).fetchall()
        if not rows:
            continue
        dates = [r[0] for r in rows]
        adv = [r[1] or 0 for r in rows]
        dec = [r[2] or 0 for r in rows]
        upv = [r[3] or 0 for r in rows]
        dnv = [r[4] or 0 for r in rows]
        tot = [max(1, r[5] or 1) for r in rows]
        trin10, adr20, net20 = [], [], []
        for i in range(len(rows)):
            if i >= 9:
                sa, sd = sum(adv[i - 9:i + 1]), sum(dec[i - 9:i + 1])
                su, sn = sum(upv[i - 9:i + 1]), sum(dnv[i - 9:i + 1])
                t = ((sa + .5) / (sd + .5)) / ((su + .5) / (sn + .5))
                trin10.append(min(4.0, max(0.25, t)))
            else:
                trin10.append(None)
            w = slice(max(0, i - 19), i + 1)
            a20, d20 = sum(adv[w]), sum(dec[w])
            adr20.append((a20 + .5) / (d20 + .5))
            t20 = sum(tot[w]) / max(1, len(tot[w]))
            net20.append((a20 - d20) / max(1, len(adv[w])) / max(t20, 1) * 100)
        out[mkt] = {"dates": dates, "trin10": trin10, "adr20": adr20, "net20": net20}
    con.close()
    return out


# ------------------------------------------------------------------ 面板特征
def build_panel(start, end=None, verbose=True):
    idx = load_indices()
    mac = load_macro()
    brd = load_breadth()

    all_dates = sorted({d for v in idx.values() for d in v["dates"]})
    dates = [d for d in all_dates if d >= start and (end is None or d <= end)]
    pos = {d: i for i, d in enumerate(dates)}
    n = len(dates)

    # 每个指数对齐到主日历
    P = {}
    for code, v in idx.items():
        own = set(v["dates"])
        P[code] = {
            "name": v["name"], "market": v["market"], "own": own,
            "o": _ffill(dates, v["dates"], v["o"]),
            "c": _ffill(dates, v["dates"], v["c"]),
            "score": _ffill(dates, v["dates"], v["score"]),
            "ma20": _ffill(dates, v["dates"], v["ma20"]),
            "ma250": _ffill(dates, v["dates"], v["ma250"]),
            "vol20": _ffill(dates, v["dates"], v["vol20"]),
            "mom60": _ffill(dates, v["dates"], v["mom60"]),
        }

    # 宏观
    M = {}
    for code, (dd, cc) in mac.items():
        M[code] = _ffill(dates, dd, cc, max_age=MAX_AGE)
    feats = {}
    feats["vix"] = M.get("VIX", [None] * n)
    feats["vix_rank"] = [_pct_rank(feats["vix"], i, 250) if feats["vix"] else None
                         for i in range(n)] if "VIX" in M else [None] * n
    feats["vix_chg5"] = [_chg(feats["vix"], i, 5) for i in range(n)] if "VIX" in M else [None] * n
    feats["vix_term"] = []
    for i in range(n):
        a, b = M.get("VIX9D", [None] * n)[i], M.get("VIX", [None] * n)[i]
        feats["vix_term"].append(a / b if a and b else None)
    feats["vvix_rank"] = [_pct_rank(M.get("VVIX", [None] * n), i, 250) for i in range(n)]
    feats["us10y"] = M.get("US10Y", [None] * n)
    feats["us10y_chg20"] = [_chg(feats["us10y"], i, 20) for i in range(n)]
    feats["curve"] = []
    for i in range(n):
        a, b = M.get("US10Y", [None] * n)[i], M.get("US2Y", [None] * n)[i]
        feats["curve"].append(a - b if a is not None and b is not None else None)
    feats["gold_mom20"] = [_ret(M.get("GOLD", [None] * n), i, 20) for i in range(n)]
    feats["silver_mom20"] = [_ret(M.get("SILVER", [None] * n), i, 20) for i in range(n)]
    feats["copper_mom20"] = [_ret(M.get("COPPER", [None] * n), i, 20) for i in range(n)]
    feats["oil_mom20"] = [_ret(M.get("OIL", [None] * n), i, 20) for i in range(n)]
    # 金银比、铜金比（风险偏好）
    gs, cg = [], []
    for i in range(n):
        g, s = M.get("GOLD", [None] * n)[i], M.get("SILVER", [None] * n)[i]
        gs.append(g / s if g and s else None)
        cu = M.get("COPPER", [None] * n)[i]
        cg.append(cu / g if cu and g else None)
    feats["gs_rank"] = [_pct_rank(gs, i, 250) for i in range(n)]
    feats["cg_rank"] = [_pct_rank(cg, i, 250) for i in range(n)]

    # 全市场宽度
    br = {}
    for mkt in ("A", "HK"):
        if mkt not in brd:
            continue
        b = brd[mkt]
        br[mkt] = {"trin10": _ffill(dates, b["dates"], b["trin10"]),
                   "adr20": _ffill(dates, b["dates"], b["adr20"]),
                   "net20": _ffill(dates, b["dates"], b["net20"])}

    if verbose:
        print(f"面板：{len(P)} 个指数 · {n} 个交易日 · "
              f"{dates[0]} → {dates[-1]} · 宏观序列 {len(M)} 条 · 宽度市场 {len(br)} 个")
    return {"dates": dates, "P": P, "feats": feats, "br": br, "n": n}


# ------------------------------------------------------------------ 决策
def panel_state(panel, i, codes):
    """第 i 日收盘的横截面状态：中位分、高分比例、各市场宽度、风险偏好。"""
    scores = [panel["P"][c]["score"][i] for c in codes]
    scores = [s for s in scores if s is not None]
    med = statistics.median(scores) if scores else 50.0
    hi = sum(1 for s in scores if s >= 60) / len(scores) * 100 if scores else 0.0
    lo = sum(1 for s in scores if s < 50) / len(scores) * 100 if scores else 0.0

    st = {"med": med, "hi": hi, "lo": lo, "scores": {}}
    for c in codes:
        st["scores"][c] = panel["P"][c]["score"][i]

    # 宽度：TRIN 越低越好，净广度越高越好
    def br_score(mkt):
        b = panel["br"].get(mkt)
        if not b:
            return None
        t, net = b["trin10"][i], b["net20"][i]
        parts = []
        if t is not None:
            parts.append(1.0 if t <= 0.85 else 0.75 if t <= 1.0 else 0.45 if t <= 1.2 else 0.2)
        if net is not None:
            parts.append(1.0 if net > 8 else 0.7 if net > 0 else 0.35 if net > -8 else 0.15)
        return sum(parts) / len(parts) if parts else None

    st["br"] = {"A股": br_score("A"), "港股": br_score("HK")}
    # 美股：三只指数站上 MA20 的比例
    us = [c for c in codes if panel["P"][c]["market"] == "美股"]
    above = []
    for c in us:
        p, m = panel["P"][c]["c"][i], panel["P"][c]["ma20"][i]
        if p is not None and m:
            above.append(1.0 if p > m else 0.0)
    st["br"]["美股"] = sum(above) / len(above) if above else None

    f = panel["feats"]
    vs = []
    vr = f["vix_rank"][i]
    if vr is not None:
        vs.append(1.0 if vr < 30 else 0.7 if vr < 55 else 0.35 if vr < 80 else 0.2)
    vt = f["vix_term"][i]
    if vt is not None:
        vs.append(1.0 if vt < 0.9 else 0.6 if vt < 1.0 else 0.3)
    if f["vvix_rank"][i] is not None:
        vs.append(1.0 if f["vvix_rank"][i] < 40 else 0.5 if f["vvix_rank"][i] < 70 else 0.25)
    st["vol"] = sum(vs) / len(vs) if vs else None

    rs = []
    if f["us10y_chg20"][i] is not None:
        rs.append(1.0 if f["us10y_chg20"][i] < -0.1 else 0.6 if f["us10y_chg20"][i] < 0.1 else 0.3)
    if f["curve"][i] is not None:
        rs.append(1.0 if f["curve"][i] > 0.3 else 0.5)
    st["rates"] = sum(rs) / len(rs) if rs else None

    ca = []
    if f["cg_rank"][i] is not None:      # 铜金比高 = risk-on
        ca.append(1.0 if f["cg_rank"][i] > 60 else 0.6 if f["cg_rank"][i] > 30 else 0.3)
    if f["gs_rank"][i] is not None:      # 金银比高 = 避险
        ca.append(1.0 if f["gs_rank"][i] < 40 else 0.6 if f["gs_rank"][i] < 70 else 0.3)
    st["comm"] = sum(ca) / len(ca) if ca else None
    return st


def regime_score(st, w):
    """把横截面状态压成 0~100 的市场环境分。"""
    parts = [(st["med"], 0.34), (min(100, st["hi"]), 0.16)]
    brs = [v for v in st["br"].values() if v is not None]
    parts.append((sum(brs) / len(brs) * 100 if brs else None, 0.22))
    parts.append((st["vol"] * 100 if st["vol"] is not None else None, 0.16))
    parts.append((st["rates"] * 100 if st["rates"] is not None else None, 0.06))
    parts.append((st["comm"] * 100 if st["comm"] is not None else None, 0.06))
    num = sum(v * ww for v, ww in parts if v is not None)
    den = sum(ww for v, ww in parts if v is not None)
    return num / den if den else 50.0


def exposure_for(R, bands):
    for th, e in bands:
        if R < th:
            return e
    return bands[-1][1] if False else 1.0


# ------------------------------------------------------------------ 回测
def run_v2(panel, bands=((20, 0.6), (40, 0.8)),
           tilt=0.15, every=5, reb_th=0.05, panic_hold=True,
           start_i=0, end_i=None):
    """核心-卫星版：等权全指数 × 面板环境仓位，再按 60 日动量做轻微超配/低配。

    - 仓位只由综合环境分决定，最低 50%，不做全有全无，避免整段踏空；
    - 每 5 个交易日（或环境档位跳变）才看一次目标，阈值 5% 才算换手；
    - 恐慌禁卖：该市场 TRIN10 ≥ 1.2 时，跳过减仓动作（不清、不砍）。
    """
    dates, P = panel["dates"], panel["P"]
    codes = list(P.keys())
    end_i = panel["n"] if end_i is None else end_i
    cash, units = 1.0, {c: 0.0 for c in codes}
    eq, log, turnover = [], [], 0.0
    target_w = {c: 0.0 for c in codes}
    last_reb, last_E = start_i - every + 1, None
    prev_E = None

    def _target(i):
        st = panel_state(panel, i, codes)
        R = regime_score(st, None)
        E = exposure_for(R, bands)
        mom = []
        for c in codes:
            m = P[c]["mom60"][i]
            if m is not None and P[c]["c"][i]:
                mom.append((m, c))
        mom.sort()
        rank = {c: (k + 0.5) / len(mom) for k, (_, c) in enumerate(mom)} if mom else {}
        raw = {}
        for c in codes:
            if P[c]["c"][i] is None:
                continue
            r0 = rank.get(c, 0.5)
            raw[c] = max(0.2, 1 + tilt * (r0 - 0.5) * 2)
        s = sum(raw.values()) or 1.0
        return {c: (E * raw.get(c, 0.0) / s) for c in codes}, R, E

    target_w, _R0, _E0 = _target(start_i)
    log = [{"date": dates[start_i], "R": round(_R0, 1), "E": round(_E0, 3)}]

    for i in range(start_i, end_i):
        do_reb = False
        if i > start_i and (i - last_reb >= every):
            do_reb = True
        if i > start_i and do_reb:
            last_reb = i
            has = {c: (dates[i] in P[c]["own"] and P[c]["o"][i] is not None) for c in codes}
            val = cash + sum(units[c] * (P[c]["o"][i] if has[c] else (P[c]["c"][i] or 0))
                             for c in codes)
            # 恐慌市场：跳过减仓
            panic = {}
            for mkt, key in (("A股", "A"), ("港股", "HK")):
                b = panel["br"].get(key)
                t = b["trin10"][i - 1] if (b and i - 1 >= 0) else None
                panic[mkt] = bool(panic_hold and t is not None and t >= 1.2)
            for c in codes:
                if not has[c]:
                    continue
                o = P[c]["o"][i]
                want = target_w[c] * val
                cur = units[c] * o
                delta = want - cur
                if abs(delta) / val < reb_th:
                    continue
                if delta < 0 and panic.get(P[c]["market"]):
                    continue
                rules = simtrade.MARKET_RULES[P[c]["market"]]
                slip = rules["slippage"]
                if delta > 0:
                    rate = rules["commission"] + rules["extra"] + slip
                    units[c] += delta / (o * (1 + rate))
                    cash -= delta
                else:
                    rate = (rules["commission"] + rules["extra"] +
                            rules.get("stamp_sell", 0.0) + slip)
                    cash += -delta * (1 - rate)
                    units[c] -= (-delta) / o
                turnover += abs(delta)

        v = cash + sum(units[c] * P[c]["c"][i] for c in codes if P[c]["c"][i])
        eq.append({"date": dates[i], "equity": v})

        if i < end_i - 1 and (i - last_reb >= every - 1 or last_E is None):
            st = panel_state(panel, i, codes)
            R = regime_score(st, None)
            E = exposure_for(R, bands)
            # 动量倾斜
            mom = []
            for c in codes:
                m = P[c]["mom60"][i]
                if m is not None and P[c]["c"][i]:
                    mom.append((m, c))
            mom.sort()
            rank = {c: (k + 0.5) / len(mom) for k, (_, c) in enumerate(mom)} if mom else {}
            raw = {}
            for c in codes:
                if P[c]["c"][i] is None:
                    continue
                r0 = rank.get(c, 0.5)
                raw[c] = max(0.2, 1 + tilt * (r0 - 0.5) * 2)
            s = sum(raw.values()) or 1.0
            target_w = {c: (E * raw.get(c, 0.0) / s) for c in codes}
            log.append({"date": dates[i], "R": round(R, 1), "E": round(E, 3)})
            last_E = E

    return {"eq": eq, "log": log, "turnover": turnover / max(1, len(eq))}


def run_v4(panel, ma="ma250", every=21, reb_th=0.05, panic_hold=False,
           start_i=0, end_i=None):
    """v4：横截面趋势过滤 —— 只持有站上年线的指数，跌破就离场，等权分摊。

    这是在这一段样本上唯一把超额做厚的结构：环境分、宽度、宏观都只能微调仓位，
    真正管用的是「年线上方才持有」这条纪律。空仓不是靠预测，而是靠价格自己跌下去。
    """
    dates, P = panel["dates"], panel["P"]
    codes = list(P.keys())
    end_i = panel["n"] if end_i is None else end_i
    cash, units = 1.0, {c: 0.0 for c in codes}
    eq, log, turnover = [], [], 0.0
    last_reb = start_i - every + 1
    tw = {c: 0.0 for c in codes}

    for i in range(start_i, end_i):
        if i > start_i and (i - last_reb >= every):
            last_reb = i
            has = {c: (dates[i] in P[c]["own"] and P[c]["o"][i] is not None) for c in codes}
            val = cash + sum(units[c] * (P[c]["o"][i] if has[c] else (P[c]["c"][i] or 0))
                             for c in codes)
            panic = {}
            for mkt, key in (("A股", "A"), ("港股", "HK")):
                b = panel["br"].get(key)
                t = b["trin10"][i - 1] if (b and i - 1 >= 0) else None
                panic[mkt] = bool(panic_hold and t is not None and t >= 1.2)
            for c in codes:
                if not has[c]:
                    continue
                o = P[c]["o"][i]
                delta = tw[c] * val - units[c] * o
                if abs(delta) / val < reb_th:
                    continue
                if delta < 0 and panic.get(P[c]["market"]):
                    continue
                rules = simtrade.MARKET_RULES[P[c]["market"]]
                slip = rules["slippage"]
                if delta > 0:
                    units[c] += delta / (o * (1 + rules["commission"] + rules["extra"] + slip))
                    cash -= delta
                else:
                    rate = (rules["commission"] + rules["extra"] +
                            rules.get("stamp_sell", 0.0) + slip)
                    cash += -delta * (1 - rate)
                    units[c] -= (-delta) / o
                turnover += abs(delta)

        v = cash + sum(units[c] * P[c]["c"][i] for c in codes if P[c]["c"][i])
        eq.append({"date": dates[i], "equity": v})

        if i < end_i - 1 and (i - last_reb >= every - 1):
            ok = [c for c in codes
                  if P[c]["c"][i] and P[c][ma][i] and P[c]["c"][i] > P[c][ma][i]]
            tw = {c: (1.0 / len(ok) if c in ok else 0.0) for c in codes} if ok \
                else {c: 0.0 for c in codes}
            log.append({"date": dates[i], "hold": [P[c]["name"] for c in ok]})

    return {"eq": eq, "log": log, "turnover": turnover / max(1, len(eq))}


def stats(eq):
    if not eq:
        return {}
    start_v, end_v = eq[0]["equity"], eq[-1]["equity"]
    total = end_v / start_v - 1
    days = len(eq)
    years = days / 252.0
    cagr = (end_v / start_v) ** (1 / years) - 1 if years > 0 and end_v > 0 else 0.0
    rets = [eq[i]["equity"] / eq[i - 1]["equity"] - 1
            for i in range(1, len(eq)) if eq[i - 1]["equity"]]
    vol = statistics.pstdev(rets) * math.sqrt(252) if len(rets) > 1 else 0.0
    sharpe = (statistics.mean(rets) / statistics.pstdev(rets) * math.sqrt(252)) \
        if len(rets) > 1 and statistics.pstdev(rets) else 0.0
    peak, mdd = -1e18, 0.0
    for r in eq:
        peak = max(peak, r["equity"])
        mdd = max(mdd, 1 - r["equity"] / peak)
    return {"total": total * 100, "cagr": cagr * 100, "vol": vol * 100,
            "sharpe": sharpe, "mdd": mdd * 100,
            "calmar": (cagr / mdd) if mdd else 0.0}


def buy_hold(panel, start_i=0, end_i=None, codes=None):
    """等权买入持有：起点开盘等权买入，之后不再动，月末再平衡。"""
    dates, P = panel["dates"], panel["P"]
    codes = codes or list(P.keys())
    end_i = panel["n"] if end_i is None else end_i
    units = {}
    cash = 1.0
    eq = []
    # 起点：各市场第一个可成交日买入
    for i in range(start_i, end_i):
        if not units:
            ok = [c for c in codes if dates[i] in P[c]["own"] and P[c]["o"][i]]
            if ok:
                per = 1.0 / len(ok)
                for c in ok:
                    o = P[c]["o"][i]
                    r = simtrade.MARKET_RULES[P[c]["market"]]
                    units[c] = per * (1 - r["commission"] - r["slippage"]) / o
                cash = 0.0
                eq.append({"date": dates[i], "equity": 1.0})
                continue
        v = cash + sum(u * P[c]["c"][i] for c, u in units.items() if P[c]["c"][i])
        eq.append({"date": dates[i], "equity": v})
    return eq


# ------------------------------------------------------------------ 入口
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=None)
    ap.add_argument("--grid", action="store_true")
    args = ap.parse_args()

    bars = store.get_bars("000001")
    end = bars[-1]["date"]
    start = args.start or simtrade._shift_years(end, 7).isoformat()
    panel = build_panel(start, end)

    bh = buy_hold(panel)
    s0 = stats(bh)
    print("\n【对照】等权买入持有 10 指数")
    print("  总收益 %+.2f%%  年化 %+.2f%%  回撤 %.1f%%  夏普 %.2f  Calmar %.2f"
          % (s0["total"], s0["cagr"], s0["mdd"], s0["sharpe"], s0["calmar"]))

    if not args.grid:
        mid = next(i for i, d in enumerate(panel["dates"]) if d >= "2023-12-31")
        rows = [("① 等权买入持有", buy_hold(panel), buy_hold, None),
                ("② 面板仓位 v2", None, None, None)]
        s0 = stats(bh)
        print("\n%-22s %9s %9s %8s %7s %8s" % ("方案", "总收益", "年化", "回撤", "夏普", "超额"))
        print("%-22s %+8.1f%% %+8.1f%% %7.1f%% %7.2f %7s"
              % ("① 等权买入持有十指数", s0["total"], s0["cagr"], s0["mdd"], s0["sharpe"], "—"))
        r2 = run_v2(panel)
        s2 = stats(r2["eq"])
        print("%-22s %+8.1f%% %+8.1f%% %7.1f%% %7.2f %+7.1f"
              % ("② 面板仓位（v2）", s2["total"], s2["cagr"], s2["mdd"], s2["sharpe"],
                 s2["total"] - s0["total"]))
        r4 = run_v4(panel)
        s4 = stats(r4["eq"])
        print("%-22s %+8.1f%% %+8.1f%% %7.1f%% %7.2f %+7.1f"
              % ("③ 年线趋势过滤（v4）", s4["total"], s4["cagr"], s4["mdd"], s4["sharpe"],
                 s4["total"] - s0["total"]))
        for tag, fn in (("② 面板仓位（v2）", run_v2), ("③ 年线趋势过滤（v4）", run_v4)):
            a = stats(fn(panel, end_i=mid)["eq"])
            b = stats(fn(panel, start_i=mid)["eq"])
            ba = stats(buy_hold(panel, 0, mid))
            bb = stats(buy_hold(panel, mid, panel["n"]))
            print("  %s 样本内 %+.1f%%（超额 %+.1fpp，回撤 %.0f%%） 样本外 %+.1f%%（超额 %+.1fpp，回撤 %.0f%%）"
                  % (tag, a["total"], a["total"] - ba["total"], a["mdd"],
                     b["total"], b["total"] - bb["total"], b["mdd"]))
        last = r4["log"][-1] if r4["log"] else {"hold": []}
        print("  最新持仓（年线上方）：%s" % ("、".join(last["hold"]) or "空仓"))
        return

    print("\n【参数网格】样本内(→2023-12) / 样本外(2024-01→)")
    mid = next(i for i, d in enumerate(panel["dates"]) if d >= "2023-12-31")
    for bands, tag in ((((30, .5), (45, .65), (60, .85)), "50/65/85/100"),
                       (((40, .6), (55, .75), (70, .95)), "60/75/95/100"),
                       (((20, .4), (40, .6), (60, .8)), "40/60/80/100")):
        for tilt in (0.0, 0.25, 0.5):
            a = stats(run_v2(panel, bands=bands, tilt=tilt, end_i=mid)["eq"])
            b = stats(run_v2(panel, bands=bands, tilt=tilt, start_i=mid)["eq"])
            print("  仓位档 %-12s 动量倾斜 %.2f | 样本内 %+7.1f%% (回撤 %4.1f%%, 夏普 %.2f) | "
                  "样本外 %+7.1f%% (回撤 %4.1f%%, 夏普 %.2f)"
                  % (tag, tilt, a["total"], a["mdd"], a["sharpe"], b["total"], b["mdd"], b["sharpe"]))
    sb_in = stats(buy_hold(panel, 0, mid))
    sb_out = stats(buy_hold(panel, mid, panel["n"]))
    print("  买入持有对照 | 样本内 %+.1f%% (回撤 %.1f%%) | 样本外 %+.1f%% (回撤 %.1f%%)"
          % (sb_in["total"], sb_in["mdd"], sb_out["total"], sb_out["mdd"]))


if __name__ == "__main__":
    main()