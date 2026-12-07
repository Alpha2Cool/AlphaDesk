# -*- coding: utf-8 -*-
"""跨资产联动：把商品、波动率、美债收益率与指数对齐，产出相关性、
风险偏好读数（regime）以及给预测模型用的外生特征。"""
import bisect
import datetime
import math
from statistics import mean, pstdev

from . import macro, store

_cache = {}
MAX_AGE_DAYS = 10          # 宏观序列允许的最大滞后（自然日），超过视为缺失
CHART_CODES = ["GOLD", "OIL", "COPPER", "VIX", "US10Y"]


def _d(s):
    return datetime.date.fromisoformat(s)


def _load(code):
    bars = store.get_bars(code)
    return [b["date"] for b in bars], [float(b["close"]) for b in bars]


def _align(dates_i, dates_m, closes_m):
    """把宏观序列前向填充到指数日期上，滞后过久返回 None。"""
    out = []
    for d in dates_i:
        j = bisect.bisect_right(dates_m, d) - 1
        if j < 0:
            out.append(None)
            continue
        age = (_d(d) - _d(dates_m[j])).days
        out.append(closes_m[j] if age <= MAX_AGE_DAYS else None)
    return out


def _logret(a, b):
    if not a or not b or a <= 0 or b <= 0:
        return None
    try:
        return math.log(b / a)
    except ValueError:
        return None


def _corr(xs, ys, win):
    """对数收益相关系数（两段都必须有效）。"""
    n = min(len(xs), len(ys))
    rx, ry = [], []
    for i in range(max(1, n - win), n):
        if xs[i] is None or ys[i] is None or xs[i - 1] is None or ys[i - 1] is None:
            rx.append(None); ry.append(None); continue
        rx.append(_logret(xs[i - 1], xs[i])); ry.append(_logret(ys[i - 1], ys[i]))
    pairs = [(a, b) for a, b in zip(rx, ry) if a is not None and b is not None]
    if len(pairs) < 25:
        return None
    ax, ay = [p[0] for p in pairs], [p[1] for p in pairs]
    mx, my = mean(ax), mean(ay)
    sx, sy = pstdev(ax), pstdev(ay)
    if sx == 0 or sy == 0:
        return None
    cov = sum((ax[i] - mx) * (ay[i] - my) for i in range(len(ax))) / len(ax)
    return cov / (sx * sy)


def _pct(vals, cur):
    good = [v for v in vals if v is not None]
    if not good or cur is None:
        return None
    return sum(1 for v in good if v <= cur) / len(good) * 100


def _tanh(x):
    return math.tanh(max(-3, min(3, x)))


def panel(index_code, span_days=1300):
    """返回 {items, regime, chart, feats}；按 (指数, 最后日期) 缓存。"""
    dates_i, closes_i = _load(index_code)
    if len(dates_i) < 120:
        return None
    meta = store.get_meta(index_code) or {}
    key = (index_code, dates_i[-1], meta.get("updated_at"))
    if key in _cache:
        return _cache[key]

    aligned, dates_m, closes_m = {}, {}, {}
    for m in macro.MACRO:
        dm, cm = _load(m["code"])
        if len(dm) < 120:
            continue
        dates_m[m["code"]], closes_m[m["code"]] = dm, cm
        aligned[m["code"]] = _align(dates_i, dm, cm)

    items = []
    for m in macro.MACRO:
        code = m["code"]
        a, dm, cm = aligned.get(code), dates_m.get(code), closes_m.get(code)
        if not a or not dm:
            continue
        age = (_d(dates_i[-1]) - _d(dm[-1])).days
        if not [v for v in a if v is not None]:
            continue
        last = cm[-1]
        chg1 = cm[-1] - cm[-2] if len(cm) > 1 else None
        a20 = cm[-1] - cm[-21] if len(cm) > 21 else None
        a60 = cm[-1] - cm[-61] if len(cm) > 61 else None
        r20 = (cm[-1] / cm[-21] - 1) * 100 if len(cm) > 21 and cm[-21] else None
        r60 = (cm[-1] / cm[-61] - 1) * 100 if len(cm) > 61 and cm[-61] else None
        c60, c250 = _corr(closes_i, a, 60), _corr(closes_i, a, 250)
        items.append({
            "code": code, "name": m["name"], "short": m["short"], "unit": m["unit"], "kind": m["kind"],
            "last": round(last, 2), "date": dm[-1], "age": age,
            "chg1": round(chg1, 3) if chg1 is not None else None,
            "abs20": round(a20, 3) if a20 is not None else None,
            "abs60": round(a60, 3) if a60 is not None else None,
            "ret20": round(r20, 2) if r20 is not None else None,
            "ret60": round(r60, 2) if r60 is not None else None,
            "corr60": round(c60, 3) if c60 is not None else None,
            "corr250": round(c250, 3) if c250 is not None else None,
            "spark": [round(x, 3) for x in cm[-60:]],
        })

    # ---------- 风险偏好读数 ----------
    drivers, parts = [], []

    def add(name, val, weight, note):
        if val is None:
            return
        parts.append((val, weight))
        drivers.append({"name": name, "score": round(val * 100, 1), "note": note})

    def ratio_mom(c1, c2, scale):
        a1, a2 = aligned.get(c1), aligned.get(c2)
        if not a1 or not a2 or a1[-1] is None or a1[-22] is None or a2[-1] is None or a2[-22] is None:
            return None
        r = _logret(a1[-22] / a2[-22], a1[-1] / a2[-1])
        return None if r is None else 0.5 + 0.5 * _tanh(r / scale)

    def mom(code, scale, sign=1):
        a = aligned.get(code)
        if not a or a[-1] is None or a[-22] is None:
            return None
        r = _logret(a[-22], a[-1])
        return None if r is None else 0.5 + sign * 0.5 * _tanh(r / scale)

    def vix_level():
        a = aligned.get("VIX")
        if not a or a[-1] is None:
            return None
        vals = [v for v in a[-250:] if v is not None]
        if len(vals) < 60:
            return None
        p = _pct(vals, a[-1])
        return None if p is None else max(0.0, min(1.0, 1 - p / 100))

    def rate_chg():
        a = aligned.get("US10Y")
        if not a or a[-1] is None or a[-22] is None:
            return None
        return 0.5 - 0.5 * _tanh((a[-1] - a[-22]) / 0.25)

    def vix_term():
        v, s = aligned.get("VIX"), aligned.get("VIX9D")
        if not v or not s or v[-1] is None or s[-1] is None or not v[-1]:
            return None
        return 0.5 - 0.5 * _tanh((s[-1] / v[-1] - 1) / 0.15)

    add("铜金比", ratio_mom("COPPER", "GOLD", 0.05), 0.20, "铜相对黄金走强 = 工业需求与风险偏好回升")
    add("原油动量", mom("OIL", 0.15), 0.14, "油价走强多对应需求扩张，过快上涨则转为通胀压力")
    add("VIX 水位", vix_level(), 0.18, "VIX 处于近一年低位，通常对应风险偏好区间")
    add("黄金动量", mom("GOLD", 0.08, -1), 0.12, "金价走强多为避险需求上升，对权益偏负面")
    add("金银比", ratio_mom("SILVER", "GOLD", 0.06), 0.10, "白银相对黄金走强，常是风险偏好改善的旁证")
    add("长端利率", rate_chg(), 0.14, "10 年美债收益率快速上行会抬高估值折现率")
    add("波动率期限", vix_term(), 0.12, "VIX9D 高于 VIX（曲线倒挂）说明短期压力集中")

    if parts:
        tot = sum(w for _, w in parts)
        rscore = sum(v * w for v, w in parts) / tot * 100
    else:
        rscore = None
    if rscore is None:
        label, note = "数据不足", "跨资产序列尚未就绪"
    elif rscore >= 62:
        label, note = "风险偏好", "商品与波动率同向支持风险资产"
    elif rscore >= 45:
        label, note = "中性", "跨资产信号分歧，方向不明"
    elif rscore >= 34:
        label, note = "谨慎", "避险因子开始占优，控制仓位"
    else:
        label, note = "避险", "波动率与黄金同步走强，风险资产承压"

    # ---------- 归一化图表 ----------
    chart = {"dates": [], "series": []}
    axis = dates_m.get("GOLD") or []
    if axis:
        axis = axis[max(0, len(axis) - span_days):]
        chart["dates"] = axis
        for code in CHART_CODES:
            dm, cm = dates_m.get(code), closes_m.get(code)
            if not dm:
                continue
            a = _align(axis, dm, cm)
            first = next((v for v in a if v is not None), None)
            if not first:
                continue
            chart["series"].append({"code": code, "name": macro.BY_CODE[code]["short"],
                                    "data": [round(v / first * 100, 2) if v is not None else None for v in a]})

    # ---------- 预测特征 ----------
    # 只用 4 个在样本外较稳定的因子：铜 20 日、原油 20 日、VIX 20 日变化、铜金比 20 日。
    # 黄金动量、10Y 利率、VIX9D 等只进入风险偏好读数，不进入回归，避免过拟合。
    feats = []
    for i in range(len(dates_i)):
        if i < 21:
            feats.append(None); continue
        cu, oil_a, au, vix_a = (aligned.get("COPPER"), aligned.get("OIL"), aligned.get("GOLD"), aligned.get("VIX"))
        if any(x is None or x[i] is None or x[i - 21] is None for x in (cu, oil_a, au, vix_a)):
            feats.append(None); continue
        f1 = _logret(cu[i - 21], cu[i])
        f2 = _logret(oil_a[i - 21], oil_a[i])
        f3 = vix_a[i] / vix_a[i - 21] - 1 if vix_a[i - 21] else None
        f4 = _logret(cu[i - 21] / au[i - 21], cu[i] / au[i])
        if None in (f1, f2, f3, f4):
            feats.append(None); continue
        feats.append([f1, f2, f3, f4])

    out = {"items": items,
           "regime": {"score": round(rscore, 1) if rscore is not None else None,
                      "label": label, "note": note, "drivers": drivers},
           "chart": chart, "feats": feats, "dates": dates_i}
    _cache[key] = out
    return out


def regime_score(index_code):
    p = panel(index_code)
    if not p or p["regime"]["score"] is None:
        return None
    return p["regime"]["score"] / 100.0


def invalidate():
    _cache.clear()
