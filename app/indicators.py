# -*- coding: utf-8 -*-
"""技术指标计算（纯 Python，无第三方依赖）。所有序列与 K 线等长，暖机期为 None。"""
import math
from statistics import mean, pstdev


def sma(v, n):
    out = [None] * len(v)
    s = 0.0
    for i, x in enumerate(v):
        s += x
        if i >= n:
            s -= v[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(v, n):
    out = [None] * len(v)
    k = 2.0 / (n + 1)
    prev = None
    for i, x in enumerate(v):
        if x is None:
            continue
        if prev is None:
            out[i] = x
        else:
            out[i] = x * k + prev * (1 - k)
        prev = out[i]
    return out


def _ema_from(v, n, seed_idx):
    """标准 EMA：首个值用前 n 个简单均值做种子。"""
    out = [None] * len(v)
    if len(v) < n:
        return out
    seed = sum(v[:n]) / n
    out[n - 1] = seed
    k = 2.0 / (n + 1)
    for i in range(n, len(v)):
        out[i] = v[i] * k + out[i - 1] * (1 - k)
    return out


def rsi(v, n=14):
    """Wilder RSI。"""
    out = [None] * len(v)
    if len(v) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        ch = v[i] - v[i - 1]
        gains += max(ch, 0.0)
        losses += max(-ch, 0.0)
    ag, al = gains / n, losses / n
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(v)):
        ch = v[i] - v[i - 1]
        ag = (ag * (n - 1) + max(ch, 0.0)) / n
        al = (al * (n - 1) + max(-ch, 0.0)) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def macd(v, fast=12, slow=26, signal=9):
    dif = [None] * len(v)
    f, s = _ema_from(v, fast, 0), _ema_from(v, slow, 0)
    for i in range(len(v)):
        if f[i] is not None and s[i] is not None:
            dif[i] = f[i] - s[i]
    valid = [(i, dif[i]) for i in range(len(v)) if dif[i] is not None]
    dea = [None] * len(v)
    if len(valid) >= signal:
        seed = sum(x for _, x in valid[:signal]) / signal
        dea[valid[signal - 1][0]] = seed
        k = 2.0 / (signal + 1)
        for j in range(signal, len(valid)):
            i = valid[j][0]
            dea[i] = valid[j][1] * k + dea[valid[j - 1][0]] * (1 - k)
    hist = [None] * len(v)
    for i in range(len(v)):
        if dif[i] is not None and dea[i] is not None:
            hist[i] = (dif[i] - dea[i]) * 2
    return dif, dea, hist


def kdj(high, low, close, n=9, m1=3, m2=3):
    k_out = [None] * len(close)
    d_out = [None] * len(close)
    j_out = [None] * len(close)
    k = d = 50.0
    for i in range(len(close)):
        if i < n - 1:
            continue
        hh = max(high[i - n + 1:i + 1])
        ll = min(low[i - n + 1:i + 1])
        rsv = 50.0 if hh == ll else (close[i] - ll) / (hh - ll) * 100
        k = (2.0 / 3) * k + (1.0 / 3) * rsv
        d = (2.0 / 3) * d + (1.0 / 3) * k
        k_out[i], d_out[i], j_out[i] = k, d, 3 * k - 2 * d
    return k_out, d_out, j_out


def boll(close, n=20, k=2):
    mid = sma(close, n)
    up = [None] * len(close)
    low = [None] * len(close)
    width = [None] * len(close)
    pb = [None] * len(close)
    for i in range(len(close)):
        if mid[i] is None:
            continue
        sd = pstdev(close[i - n + 1:i + 1])
        up[i] = mid[i] + k * sd
        low[i] = mid[i] - k * sd
        width[i] = (up[i] - low[i]) / mid[i] * 100 if mid[i] else None
        rng = up[i] - low[i]
        pb[i] = (close[i] - low[i]) / rng * 100 if rng else 50.0
    return mid, up, low, width, pb


def atr(high, low, close, n=14):
    tr = [None] * len(close)
    for i in range(len(close)):
        if i == 0:
            tr[i] = high[i] - low[i]
        else:
            tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    out = [None] * len(close)
    if len(close) <= n:
        return out
    out[n] = sum(tr[1:n + 1]) / n
    for i in range(n + 1, len(close)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def obv(close, volume):
    out = [0.0] * len(close)
    for i in range(1, len(close)):
        if close[i] > close[i - 1]:
            out[i] = out[i - 1] + volume[i]
        elif close[i] < close[i - 1]:
            out[i] = out[i - 1] - volume[i]
        else:
            out[i] = out[i - 1]
    return out


def bias(close, n):
    m = sma(close, n)
    return [None if m[i] is None or not m[i] else (close[i] - m[i]) / m[i] * 100
            for i in range(len(close))]


def rolling_max(v, n):
    """单调队列 O(n) 求滑动窗口最大值。"""
    from collections import deque
    out = [None] * len(v)
    dq = deque()
    for i, x in enumerate(v):
        while dq and v[dq[-1]] <= x:
            dq.pop()
        dq.append(i)
        while dq[0] <= i - n:
            dq.popleft()
        if i >= n - 1:
            out[i] = v[dq[0]]
    return out


def rolling_min(v, n):
    from collections import deque
    out = [None] * len(v)
    dq = deque()
    for i, x in enumerate(v):
        while dq and v[dq[-1]] >= x:
            dq.pop()
        dq.append(i)
        while dq[0] <= i - n:
            dq.popleft()
        if i >= n - 1:
            out[i] = v[dq[0]]
    return out


def drawdown(v, n):
    """相对 n 日最高点的回撤百分比（正数）。"""
    mx = rolling_max(v, n)
    return [None if mx[i] is None or not mx[i] else (mx[i] - v[i]) / mx[i] * 100
            for i in range(len(v))]


def pct_rank(v, n=250):
    """当前值在近 n 日区间中的分位（0-100）。"""
    from collections import deque
    out = [None] * len(v)
    mn, mx = deque(), deque()
    for i, x in enumerate(v):
        while mn and v[mn[-1]] >= x:
            mn.pop()
        mn.append(i)
        while mx and v[mx[-1]] <= x:
            mx.pop()
        mx.append(i)
        if i >= n:
            if mn[0] <= i - n:
                mn.popleft()
            if mx[0] <= i - n:
                mx.popleft()
        if i < n - 1:
            continue
        lo, hi = v[mn[0]], v[mx[0]]
        out[i] = 50.0 if hi == lo else (v[i] - lo) / (hi - lo) * 100
    return out


def realized_vol(close, n):
    """年化波动率（%）。"""
    lr = [None] + [math.log(close[i] / close[i - 1]) if close[i - 1] > 0 else 0.0
                   for i in range(1, len(close))]
    out = [None] * len(close)
    for i in range(len(close)):
        if i < n:
            continue
        win = lr[i - n + 1:i + 1]
        if any(x is None for x in win):
            continue
        out[i] = pstdev(win) * math.sqrt(252) * 100
    return out


def momentum(close, n):
    out = [None] * len(close)
    for i in range(len(close)):
        if i >= n and close[i - n] > 0:
            out[i] = (close[i] / close[i - n] - 1) * 100
    return out


def compute(bars):
    """输入 bars 列表，输出全部指标序列（dict of list）与最新快照。"""
    dates = [b["date"] for b in bars]
    o = [b["open"] for b in bars]
    h = [b["high"] for b in bars]
    l = [b["low"] for b in bars]
    c = [b["close"] for b in bars]
    v = [b["volume"] for b in bars]
    a = [b["amount"] for b in bars]

    ma = {n: sma(c, n) for n in (5, 10, 20, 30, 60, 120, 250)}
    dif, dea, hist = macd(c)
    k, d, j = kdj(h, l, c)
    bmid, bup, blow, bwidth, pb = boll(c)
    a14 = atr(h, l, c, 14)
    ob = obv(c, v)

    ind = {
        "ma5": ma[5], "ma10": ma[10], "ma20": ma[20], "ma30": ma[30],
        "ma60": ma[60], "ma120": ma[120], "ma250": ma[250],
        "dif": dif, "dea": dea, "hist": hist,
        "k": k, "d": d, "j": j,
        "boll_mid": bmid, "boll_up": bup, "boll_low": blow,
        "boll_width": bwidth, "pct_b": pb,
        "atr14": a14,
        "obv": ob,
        "rsi6": rsi(c, 6), "rsi14": rsi(c, 14), "rsi24": rsi(c, 24),
        "bias6": bias(c, 6), "bias12": bias(c, 12), "bias24": bias(c, 24),
        "vol20": realized_vol(c, 20), "vol60": realized_vol(c, 60),
        "dd60": drawdown(c, 60), "dd250": drawdown(c, 250),
        "rank250": pct_rank(c, 250),
        "mom5": momentum(c, 5), "mom20": momentum(c, 20),
        "mom60": momentum(c, 60), "mom120": momentum(c, 120),
        "volma20": sma(v, 20), "volma60": sma(v, 60),
    }

    i = len(c) - 1
    snap = {"date": dates[i], "close": c[i], "open": o[i], "high": h[i], "low": l[i],
            "volume": v[i], "amount": a[i], "prev_close": c[i - 1] if i else c[i]}
    for key in ("ma5", "ma10", "ma20", "ma30", "ma60", "ma120", "ma250", "dif", "dea", "hist",
                "k", "d", "j", "boll_up", "boll_mid", "boll_low", "boll_width", "pct_b",
                "atr14", "rsi6", "rsi14", "rsi24", "bias6", "bias12", "bias24",
                "vol20", "vol60", "dd60", "dd250", "rank250", "mom5", "mom20", "mom60",
                "mom120", "volma20"):
        snap[key] = ind[key][i]

    snap["pct"] = (c[i] / c[i - 1] - 1) * 100 if i and c[i - 1] else 0.0
    snap["atr_pct"] = (snap["atr14"] / c[i] * 100) if snap["atr14"] else None
    snap["vol_ratio"] = (v[i] / snap["volma20"]) if snap["volma20"] else None
    snap["bars"] = len(c)

    # 近 250 日区间上下沿（供图表标注关键位）
    if len(c) >= 250:
        win = c[-250:]
        snap["high250"] = max(h[-250:])
        snap["low250"] = min(l[-250:])
        snap["high60"] = max(h[-60:])
        snap["low60"] = min(l[-60:])
        snap["high20"] = max(h[-20:])
        snap["low20"] = min(l[-20:])

    # 均线排列与趋势状态
    ma20, ma60, ma120 = snap["ma20"], snap["ma60"], snap["ma120"]
    if ma20 and ma60 and ma120:
        if ma20 > ma60 > ma120 and c[i] > ma20:
            snap["ma_state"] = "bull"
        elif ma20 < ma60 < ma120 and c[i] < ma20:
            snap["ma_state"] = "bear"
        else:
            snap["ma_state"] = "mixed"
    else:
        snap["ma_state"] = "mixed"

    difv, deav, histv = snap["dif"], snap["dea"], snap["hist"]
    if difv is not None and deav is not None:
        prev_dif, prev_dea = ind["dif"][i - 1], ind["dea"][i - 1]
        if prev_dif is not None and prev_dea is not None and prev_dif <= prev_dea and difv > deav:
            snap["macd_state"] = "golden"
        elif prev_dif is not None and prev_dea is not None and prev_dif >= prev_dea and difv < deav:
            snap["macd_state"] = "dead"
        elif difv > deav:
            snap["macd_state"] = "bull"
        else:
            snap["macd_state"] = "bear"

    return {"dates": dates, "open": o, "high": h, "low": l, "close": c,
            "volume": v, "amount": a, "ind": ind, "snapshot": snap}
