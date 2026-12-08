# -*- coding: utf-8 -*-
"""组装图表数据、指标快照、综合评分与研判结论。"""
import datetime
import math
import threading
from statistics import mean

from . import alerts, breadth, crossasset, feed, forecast as fc, indicators, registry, store

_cache = {}
_compute_cache = {}
_compute_lock = threading.Lock()


def _compute(code):
    """按 (代码, 最后交易日) 缓存整段指标计算，避免重复算（并发时串行计算，避免重复劳动）。"""
    meta = store.get_meta(code) or {}
    key = (code, meta.get("last_date"), meta.get("updated_at"))
    d = _compute_cache.get(key)
    if d is not None:
        return d
    with _compute_lock:
        d = _compute_cache.get(key)
        if d is None:
            d = indicators.compute(_bars(code))
            _compute_cache[key] = d
    return d


def compute_cached(code):
    return _compute(code)


def _bars(code):
    bars = store.get_bars(code)
    if not bars:
        feed.fetch_index(registry.BY_CODE[code])
        bars = store.get_bars(code)
    return bars


def _slice_start(dates, span):
    if span == "all":
        return 0
    years = 5 if span == "5y" else 10
    try:
        last = datetime.date.fromisoformat(dates[-1])
        start = last.replace(year=last.year - years)
    except Exception:
        return 0
    for i, d in enumerate(dates):
        if d >= start.isoformat():
            return i
    return 0


def series(code, span="10y"):
    key = ("series", code, span)
    if key in _cache:
        return _cache[key]
    bars = _bars(code)
    meta = registry.BY_CODE[code]
    d = _compute(code)
    start = _slice_start(d["dates"], span)
    ind = {k: v[start:] for k, v in d["ind"].items()}

    conf = store.load_conf()
    lines = (conf.get("lines") or {}).get(code, [])
    payload = {
        "code": code, "name": meta["name"], "market": meta["market"],
        "dates": d["dates"][start:],
        "ohlc": [[d["open"][i], d["close"][i], d["low"][i], d["high"][i]]
                 for i in range(start, len(d["close"]))],
        "close": d["close"][start:],
        "volume": d["volume"][start:],
        "ind": ind,
        "span": span,
        "total": len(d["close"]) - start,
        "lines": lines,
    }
    _cache[key] = payload
    return payload


def _fmt(v, digits=2, suffix=""):
    if v is None:
        return "—"
    return f"{v:,.{digits}f}{suffix}"


def _score(s, cross_score=None, breadth_score=None):
    comp, detail = {}, {}

    t = [s["close"] > s["ma20"] if s["ma20"] else None,
         s["ma20"] > s["ma60"] if s["ma20"] and s["ma60"] else None,
         s["ma60"] > s["ma120"] if s["ma60"] and s["ma120"] else None,
         s["close"] > s["ma250"] if s["ma250"] else None]
    t = [x for x in t if x is not None]
    comp["trend"], detail["trend"] = (sum(t) / len(t) if t else 0.5), len(t)

    m = []
    if s["hist"] is not None:
        m.append(1.0 if s["hist"] > 0 else 0.0)
    if s["dif"] is not None:
        m.append(1.0 if s["dif"] > 0 else 0.35)
    if s["rsi14"] is not None:
        r = s["rsi14"]
        m.append(1.0 if 50 <= r <= 68 else (0.75 if 45 <= r < 50 or 68 < r <= 75 else 0.25))
    if s["mom20"] is not None:
        m.append(0.8 if s["mom20"] > 0 else 0.2)
    if s["mom60"] is not None:
        m.append(0.8 if s["mom60"] > 0 else 0.2)
    comp["momentum"] = sum(m) / len(m) if m else 0.5

    p = []
    if s["rank250"] is not None:
        r = s["rank250"]
        p.append(1.0 if 35 <= r <= 80 else (0.7 if 20 <= r < 35 or 80 < r <= 92 else 0.25))
    if s["dd60"] is not None:
        p.append(1.0 if s["dd60"] < 5 else (0.7 if s["dd60"] < 12 else 0.3))
    if s["pct_b"] is not None:
        b = s["pct_b"]
        p.append(1.0 if 20 <= b <= 95 else 0.45)
    comp["position"] = sum(p) / len(p) if p else 0.5

    v = []
    if s["vol20"] is not None:
        x = s["vol20"]
        v.append(1.0 if x < 22 else (0.65 if x < 32 else 0.25))
    if s["atr_pct"] is not None:
        v.append(1.0 if s["atr_pct"] < 2 else (0.6 if s["atr_pct"] < 3.2 else 0.3))
    comp["risk"] = sum(v) / len(v) if v else 0.5

    q = []
    if s["vol_ratio"] is not None:
        q.append(1.0 if s["vol_ratio"] > 1.05 else 0.55)
    if s["amount"] is not None and s["bars"] > 25:
        q.append(0.5)
    comp["flow"] = sum(q) / len(q) if q else 0.5

    weights = {"trend": 0.24, "momentum": 0.22, "position": 0.14,
               "risk": 0.09, "flow": 0.06, "cross": 0.13, "breadth": 0.12}
    if cross_score is not None:
        comp["cross"] = cross_score
    if breadth_score is not None:
        comp["breadth"] = breadth_score
    total_w = sum(weights[k] for k in comp if k in weights) or 1.0
    score = sum(comp[k] * weights[k] for k in comp if k in weights) / total_w * 100
    return round(score, 1), comp


def _verdict(score):
    if score >= 72:
        return "强势", "多头结构完整，趋势与动量共振"
    if score >= 58:
        return "偏强", "趋势偏多，但需留意短线节奏"
    if score >= 42:
        return "中性", "多空力量均衡，方向待选择"
    if score >= 28:
        return "偏弱", "结构转弱，反弹力度有限"
    return "弱势", "空头主导，防守优先"


def _reasons(s, comp):
    out = []
    if s["ma_state"] == "bull":
        out.append("均线呈多头排列（MA20 > MA60 > MA120），中期趋势向上")
    elif s["ma_state"] == "bear":
        out.append("均线呈空头排列（MA20 < MA60 < MA120），中期趋势向下")
    else:
        out.append("均线交织，趋势处于切换与震荡阶段")
    if s["macd_state"] in ("golden", "bull"):
        out.append(f"MACD {'金叉' if s['macd_state']=='golden' else '位于多头区间'}，动能柱 {s['hist']:+.2f}")
    else:
        out.append(f"MACD {'死叉' if s['macd_state']=='dead' else '位于空头区间'}，动能偏弱")
    if s["rsi14"] is not None:
        r = s["rsi14"]
        tag = "超买区" if r >= 70 else "超卖区" if r <= 30 else "中性区"
        out.append(f"RSI14 为 {r:.1f}（{tag}），短线情绪{'偏热' if r >= 60 else '偏冷' if r <= 40 else '平稳'}")
    if s["rank250"] is not None:
        out.append(f"价格处于近 250 日区间 {s['rank250']:.0f}% 分位，"
                   + ("接近区间上沿" if s["rank250"] >= 80 else "接近区间下沿" if s["rank250"] <= 20 else "位于区间中部"))
    if s["vol20"] is not None:
        out.append(f"20 日年化波动率 {s['vol20']:.1f}%，"
                   + ("波动偏高，注意仓位" if s["vol20"] >= 30 else "波动温和"))
    return out[:4]


def _signals(s):
    st = lambda c: "bull" if c else "neutral"
    sig = [
        {"key": "ma", "name": "均线结构", "value": {"bull": "多头排列", "bear": "空头排列", "mixed": "交织"}[s["ma_state"]],
         "state": {"bull": "bull", "bear": "bear", "mixed": "warn"}[s["ma_state"]],
         "num": s["ma20"]},
        {"key": "macd", "name": "MACD", "value": {"golden": "金叉", "dead": "死叉", "bull": "多头", "bear": "空头"}[s["macd_state"]],
         "state": {"golden": "bull", "bull": "bull", "dead": "bear", "bear": "bear"}[s["macd_state"]],
         "num": s["hist"]},
        {"key": "rsi", "name": "RSI14", "value": f"{s['rsi14']:.1f}" if s["rsi14"] else "—",
         "state": "bear" if (s["rsi14"] or 50) >= 70 else "bull" if (s["rsi14"] or 50) <= 30 else "neutral",
         "num": s["rsi14"]},
        {"key": "kdj", "name": "KDJ", "value": f"K {s['k']:.0f} / D {s['d']:.0f}" if s["k"] else "—",
         "state": "bull" if (s["k"] or 50) > (s["d"] or 50) else "bear", "num": s["j"]},
        {"key": "boll", "name": "布林 %B", "value": f"{s['pct_b']:.0f}%" if s["pct_b"] else "—",
         "state": "warn" if (s["pct_b"] or 50) >= 95 or (s["pct_b"] or 50) <= 5 else "neutral", "num": s["pct_b"]},
        {"key": "atr", "name": "ATR14", "value": f"{s['atr14']:,.1f}" if s["atr14"] else "—",
         "state": "neutral", "num": s["atr14"]},
        {"key": "vol", "name": "年化波动", "value": f"{s['vol20']:.1f}%" if s["vol20"] else "—",
         "state": "warn" if (s["vol20"] or 0) >= 30 else "neutral", "num": s["vol20"]},
        {"key": "bias", "name": "BIAS12", "value": f"{s['bias12']:+.1f}%" if s["bias12"] else "—",
         "state": "warn" if abs(s["bias12"] or 0) >= 8 else "neutral", "num": s["bias12"]},
        {"key": "dd", "name": "60 日回撤", "value": f"{s['dd60']:.1f}%" if s["dd60"] else "—",
         "state": "bear" if (s["dd60"] or 0) > 12 else "neutral", "num": s["dd60"]},
        {"key": "pos", "name": "250 日分位", "value": f"{s['rank250']:.0f}%" if s["rank250"] else "—",
         "state": "warn" if (s["rank250"] or 50) >= 90 or (s["rank250"] or 50) <= 10 else "neutral",
         "num": s["rank250"]},
        {"key": "volratio", "name": "量能比", "value": f"{s['vol_ratio']:.2f}x" if s["vol_ratio"] else "—",
         "state": "bull" if (s["vol_ratio"] or 1) >= 1.5 else "neutral", "num": s["vol_ratio"]},
        {"key": "mom", "name": "动量 20 日", "value": f"{s['mom20']:+.1f}%" if s["mom20"] else "—",
         "state": "bull" if (s["mom20"] or 0) > 0 else "bear", "num": s["mom20"]},
    ]
    return sig


def _cross_reason(cx):
    if not cx or cx["regime"]["score"] is None:
        return "跨资产序列不足，暂不纳入环境判断"
    r = cx["regime"]
    strong = [x for x in r["drivers"] if x["score"] >= 60]
    weak = [x for x in r["drivers"] if x["score"] < 40]
    txt = f"跨资产环境读数 {r['score']:.0f}/100（{r['label']}）"
    if strong:
        txt += "，利多来自" + "、".join(x["name"] for x in strong)
    if weak:
        txt += "，压制来自" + "、".join(x["name"] for x in weak)
    return txt


def _cross_signal(cx):
    if not cx or cx["regime"]["score"] is None:
        return [{"key": "cross", "name": "跨资产", "value": "—", "state": "neutral", "num": None}]
    r = cx["regime"]
    state = "bull" if r["score"] >= 62 else "bear" if r["score"] < 40 else "warn" if r["score"] < 45 else "neutral"
    return [{"key": "cross", "name": "跨资产", "value": f"{r['score']:.0f} {r['label']}",
             "state": state, "num": r["score"]}]


def _breadth_signals(market, row, samples=None):
    if not row:
        return [{"key": "trin", "name": "TRIN (Arms)", "value": "—", "state": "neutral", "num": None},
                {"key": "breadth", "name": "市场宽度", "value": "—", "state": "neutral", "num": None}]
    t = row.get("trin10") or row.get("trin")
    tstate = "neutral"
    if t is not None:
        tstate = "bear" if t >= 1.15 else "bull" if t <= 0.88 else "neutral"
    ab = row.get("above")
    astate = "neutral"
    if ab is not None:
        astate = "bear" if ab < 30 else "bull" if ab >= 70 else "neutral"
    return [
        {"key": "trin", "name": "TRIN (Arms)", "value": f"{t:.2f}" if t is not None else "—",
         "state": tstate, "num": t},
        {"key": "breadth", "name": "市场宽度", "value": f"{ab:.0f}% MA20↑" if ab is not None else "—",
         "state": astate, "num": ab},
    ]


def _breadth_reason(market, row, samples=None, source="sample"):
    if not row:
        return "宽度序列不足，暂不纳入判断"
    t, ab = row.get("trin10") or row.get("trin"), row.get("above")
    txt = f"市场宽度（{market}）"
    if t is not None:
        prefix = f"全市场 {samples} 只 TRIN" if (source == "full" and samples) else "TRIN"
        txt += f" {prefix} 10 日 {t:.2f}，" + ("量能偏向下跌股" if t > 1.05 else "量能偏向上涨股" if t < 0.95 else "量能分布均衡")
    if ab is not None:
        txt += f"；{ab:.0f}% 的核心指数站在 MA20 上方"
        if samples and source != "full":
            txt += f"（样本 {samples} 个）"
    return txt


def analysis(code, horizon=20):
    key = ("analysis", code, horizon, store.get_meta(code) and store.get_meta(code)["last_date"])
    if key in _cache:
        return _cache[key]
    bars = _bars(code)
    meta = registry.BY_CODE[code]
    d = _compute(code)
    s = d["snapshot"]
    cx = crossasset.panel(code)
    cx_score = (cx["regime"]["score"] / 100.0) if cx and cx["regime"]["score"] is not None else None
    market = meta["market"]
    bser = breadth.market_series(market)
    bscore = breadth.score(market)
    bdates = breadth.aligned(market, d["dates"]) if bser else None
    brow = bdates[-1] if bdates else None
    samples = (bser or {}).get("samples", [None])[-1] if bser else None
    score, comp = _score(s, cx_score, bscore)
    label, note = _verdict(score)

    conf = store.load_conf()
    rules_conf, lines = conf.get("rules", {}), (conf.get("lines") or {}).get(code, [])
    al = alerts.evaluate(code, {"ind": d["ind"], "close": d["close"], "bar_list": bars,
                               "snapshot": s, "breadth": bdates}, rules_conf, lines)

    f = fc.forecast(d["close"], d["dates"][-1], horizon, feats=cx["feats"] if cx else None)

    reasons = _reasons(s, comp)
    risks = []
    if (s["rsi14"] or 50) >= 70:
        risks.append("RSI 进入超买区，短线回撤概率上升")
    if (s["vol20"] or 0) >= 30:
        risks.append("波动率显著抬升，止损区间需放宽")
    if (s["rank250"] or 50) >= 92:
        risks.append("价格接近 250 日区间上沿，上方套牢盘压力")
    if (s["dd60"] or 0) >= 12:
        risks.append(f"距 60 日高点回撤 {s['dd60']:.1f}%，趋势修复需要时间")
    if s["close"] < (s["ma60"] or s["close"]):
        risks.append("价格位于 MA60 下方，中期趋势尚未转强")
    risks.append("模型基于历史统计外推，突发事件与政策变化无法被定价")

    cross_payload = None
    if cx:
        cross_payload = {"items": cx["items"], "regime": cx["regime"]}
    reasons.append(_cross_reason(cx))
    reasons.append(_breadth_reason(market, brow, samples, (bser or {}).get("source", "sample")))
    if cx and cx["regime"]["label"] == "避险":
        risks.insert(0, "跨资产环境转为避险（" + "、".join(
            d0["name"] for d0 in cx["regime"]["drivers"] if d0["score"] < 40) + "），权益承压概率上升")

    payload = {
        "code": code, "name": meta["name"], "market": meta["market"],
        "updated": (store.get_meta(code) or {}).get("updated_at"),
        "snapshot": s,
        "score": score, "verdict": label, "verdict_note": note,
        "reasons": reasons, "risks": risks,
        "signals": _signals(s) + _cross_signal(cx) + _breadth_signals(market, brow, samples),
        "levels": {
            "high20": s.get("high20"), "low20": s.get("low20"),
            "high60": s.get("high60"), "low60": s.get("low60"),
            "high250": s.get("high250"), "low250": s.get("low250"),
            "boll_up": s.get("boll_up"), "boll_low": s.get("boll_low"),
        },
        "forecast": f,
        "alerts": al,
        "lines": lines,
        "components": comp,
        "cross": cross_payload,
        "breadth": {"market": market, "latest": brow, "samples": samples,
                    "codes": (bser or {}).get("codes"), "score": bscore},
    }
    _cache[key] = payload
    return payload


def invalidate():
    _cache.clear()
    _compute_cache.clear()
