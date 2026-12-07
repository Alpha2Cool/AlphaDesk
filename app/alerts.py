# -*- coding: utf-8 -*-
"""预警规则引擎：在最近若干根 K 线上判定触发，并给出当前状态。"""
from . import registry


def _state(v):
    return v is not None


def evaluate(code, data, rules_conf=None, lines=None, lookback=12):
    """返回 {'rules': [...当前状态...], 'events': [...最近触发...]}"""
    ind = data["ind"]
    bars = data["bar_list"]
    n = len(bars)
    dates = [b["date"] for b in bars]
    c = data["close"]
    rules_conf = rules_conf or (data.get("rules_conf") or {})
    lines = lines or []
    br = data.get("breadth") or []
    events, status = [], []

    def thr(rid):
        v = rules_conf.get(rid, {}).get("threshold")
        return v if v is not None else registry.DEFAULT_RULES[rid].get("threshold")

    def enabled(rid):
        return rules_conf.get(rid, {}).get("enabled", True)

    def add(rid, i, msg, severity="mid", value=None, direction="up"):
        events.append({"rule": rid, "name": registry.DEFAULT_RULES[rid]["name"],
                       "date": dates[i], "message": msg, "severity": severity,
                       "value": None if value is None else round(value, 2),
                       "direction": direction})

    def cross(a, b, i):
        if i <= 0:
            return 0
        p, q = a[i - 1], b[i - 1]
        r, s = a[i], b[i]
        if None in (p, q, r, s):
            return 0
        if p <= q and r > s:
            return 1
        if p >= q and r < s:
            return -1
        return 0

    # 逐条规则：先算最近 lookback 内的事件，再取当前状态
    for i in range(max(1, n - lookback), n):
        # 均线突破
        for rid, key in (("ma20_cross", "ma20"), ("ma60_cross", "ma60")):
            x = cross(c, ind[key], i)
            if x and enabled(rid):
                ma = ind[key][i]
                add(rid, i, ("上穿" if x > 0 else "下破") + f" {key.upper()}（{ma:.2f}）",
                    "high" if rid == "ma60_cross" else "mid", ma, "up" if x > 0 else "down")
        # RSI 超买超卖（穿越阈值）
        for rid, sign in (("rsi_ob", 1), ("rsi_os", -1)):
            t = thr(rid)
            if not enabled(rid) or t is None:
                continue
            p, r = ind["rsi14"][i - 1], ind["rsi14"][i]
            if p is None or r is None:
                continue
            if sign > 0 and p < t <= r:
                add(rid, i, f"RSI14 升至 {r:.1f}（阈值 {t}）", "high", r)
            if sign < 0 and p > t >= r:
                add(rid, i, f"RSI14 降至 {r:.1f}（阈值 {t}）", "high", r)
        # MACD 交叉
        x = cross(ind["dif"], ind["dea"], i)
        if x and enabled("macd_cross"):
            add("macd_cross", i, "MACD " + ("金叉" if x > 0 else "死叉"),
                "mid", ind["dif"][i], "up" if x > 0 else "down")
        # 布林带突破
        if enabled("boll_break"):
            if c[i - 1] <= ind["boll_up"][i - 1] and c[i] > ind["boll_up"][i]:
                add("boll_break", i, "突破布林上轨", "high", c[i])
            elif c[i - 1] >= ind["boll_low"][i - 1] and c[i] < ind["boll_low"][i]:
                add("boll_break", i, "跌破布林下轨", "high", c[i], "down")
        # 单日异动
        if enabled("daily_move") and i > 0:
            pct = (c[i] / c[i - 1] - 1) * 100
            if abs(pct) >= (thr("daily_move") or 0):
                add("daily_move", i, f"单日{'上涨' if pct > 0 else '下跌'} {abs(pct):.2f}%",
                    "mid", pct, "up" if pct > 0 else "down")
        # 回撤
        if enabled("drawdown") and ind["dd60"][i] is not None:
            t = thr("drawdown") or 0
            if ind["dd60"][i] >= t and (ind["dd60"][i - 1] or 0) < t:
                add("drawdown", i, f"自 60 日高点回撤 {ind['dd60'][i]:.2f}%（阈值 {t}%）",
                    "high", ind["dd60"][i], "down")
        # 波动率
        if enabled("vol_spike") and ind["vol20"][i] is not None:
            t = thr("vol_spike") or 0
            if ind["vol20"][i] >= t and (ind["vol20"][i - 1] or 0) < t:
                add("vol_spike", i, f"20 日年化波动率 {ind['vol20'][i]:.1f}%（阈值 {t}%）", "mid",
                    ind["vol20"][i])
        # 分位极值
        if enabled("pct_extreme") and ind["rank250"][i] is not None:
            r = ind["rank250"][i]
            if r >= 95:
                add("pct_extreme", i, f"处于 250 日区间 {r:.0f}% 分位（高位）", "mid", r, "down")
            elif r <= 5:
                add("pct_extreme", i, f"处于 250 日区间 {r:.0f}% 分位（低位）", "mid", r, "up")
        # 量能
        if enabled("vol_surge") and ind["volma20"][i]:
            t = thr("vol_surge") or 0
            ratio = bars[i]["volume"] / ind["volma20"][i]
            if ratio >= t:
                add("vol_surge", i, f"成交量达 20 日均量 {ratio:.2f} 倍（阈值 {t}x）", "mid", ratio)
        # 市场宽度 / TRIN（Arms 指数）
        row = br[i] if i < len(br) else None
        if row:
            t = row.get("trin")
            if enabled("trin_panic") and t is not None:
                th = thr("trin_panic") or 1.3
                if t >= th and (br[i - 1] or {}).get("trin", 0) < th:
                    add("trin_panic", i, f"TRIN 升至 {t:.2f}（阈值 {th}），卖压集中在下跌股", "high", t, "down")
            if enabled("trin_euphoria") and t is not None:
                th = thr("trin_euphoria") or 0.72
                if t <= th and ((br[i - 1] or {}).get("trin") or 9) > th:
                    add("trin_euphoria", i, f"TRIN 降至 {t:.2f}（阈值 {th}），量能过度集中在上涨股", "mid", t)
            ab = row.get("above")
            if enabled("breadth_weak") and ab is not None:
                th = thr("breadth_weak") or 30
                prev = (br[i - 1] or {}).get("above")
                if ab < th and (prev is None or prev >= th):
                    add("breadth_weak", i, f"仅 {ab:.0f}% 的指数站上 MA20（阈值 {th}%），上涨扩散不足",
                        "high", ab, "down")
        # 自定义预警线
        if enabled("price_line"):
            for ln in lines:
                if c[i - 1] < ln["price"] <= c[i]:
                    add("price_line", i, f"上破预警线 {ln['label']}（{ln['price']}）", "high",
                        ln["price"])
                elif c[i - 1] > ln["price"] >= c[i]:
                    add("price_line", i, f"下破预警线 {ln['label']}（{ln['price']}）", "high",
                        ln["price"], "down")

    # 当前状态（用于指示灯）
    i = n - 1
    cur = {}
    for rid in registry.DEFAULT_RULES:
        cur[rid] = {"triggered": False, "value": None, "text": "正常"}
    if ind["ma20"][i] is not None:
        cur["ma20_cross"]["text"] = "价在 MA20 上方" if c[i] > ind["ma20"][i] else "价在 MA20 下方"
    if ind["rsi14"][i] is not None:
        r = ind["rsi14"][i]
        cur["rsi_ob"]["value"] = round(r, 1)
        cur["rsi_ob"]["triggered"] = r >= (thr("rsi_ob") or 70)
        cur["rsi_os"]["value"] = round(r, 1)
        cur["rsi_os"]["triggered"] = r <= (thr("rsi_os") or 30)
        cur["rsi_ob"]["text"] = f"RSI14 {r:.1f}"
    if data["snapshot"].get("macd_state"):
        st = data["snapshot"]["macd_state"]
        cur["macd_cross"]["text"] = {"golden": "金叉", "dead": "死叉", "bull": "多头", "bear": "空头"}[st]
        cur["macd_cross"]["triggered"] = st in ("golden", "dead")
        cur["macd_cross"]["value"] = round(ind["hist"][i], 3) if ind["hist"][i] is not None else None
    if ind["boll_up"][i] is not None:
        if c[i] > ind["boll_up"][i]:
            cur["boll_break"].update(triggered=True, text="突破上轨")
        elif c[i] < ind["boll_low"][i]:
            cur["boll_break"].update(triggered=True, text="跌破下轨")
        else:
            cur["boll_break"]["text"] = "带内运行"
        cur["boll_break"]["value"] = round(ind["pct_b"][i], 1)
    if ind["dd60"][i] is not None:
        dd = ind["dd60"][i]
        cur["drawdown"]["value"] = round(dd, 2)
        cur["drawdown"]["triggered"] = dd >= (thr("drawdown") or 8)
        cur["drawdown"]["text"] = f"回撤 {dd:.1f}%"
    if ind["vol20"][i] is not None:
        vv = ind["vol20"][i]
        cur["vol_spike"]["value"] = round(vv, 1)
        cur["vol_spike"]["triggered"] = vv >= (thr("vol_spike") or 30)
        cur["vol_spike"]["text"] = f"波动率 {vv:.1f}%"
    if ind["rank250"][i] is not None:
        rk = ind["rank250"][i]
        cur["pct_extreme"]["value"] = round(rk, 1)
        cur["pct_extreme"]["triggered"] = rk >= 95 or rk <= 5
        cur["pct_extreme"]["text"] = f"250 日分位 {rk:.0f}%"
    if ind["volma20"][i]:
        rt = bars[i]["volume"] / ind["volma20"][i]
        cur["vol_surge"]["value"] = round(rt, 2)
        cur["vol_surge"]["triggered"] = rt >= (thr("vol_surge") or 1.8)
        cur["vol_surge"]["text"] = f"{rt:.2f}x 均量"
    for ln in lines:
        near = min(abs(c[i] / ln["price"] - 1) * 100, 99)
        if near < 1.0:
            cur["price_line"]["triggered"] = True
            cur["price_line"]["text"] = f"贴近 {ln['label']} {ln['price']}"
            cur["price_line"]["value"] = ln["price"]
    if br and br[-1]:
        row = br[-1]
        t = row.get("trin")
        if t is not None:
            cur["trin_panic"]["value"] = round(t, 2)
            cur["trin_panic"]["triggered"] = t >= (thr("trin_panic") or 1.3)
            cur["trin_panic"]["text"] = f"TRIN {t:.2f}"
            cur["trin_euphoria"]["value"] = round(t, 2)
            cur["trin_euphoria"]["triggered"] = t <= (thr("trin_euphoria") or 0.72)
            cur["trin_euphoria"]["text"] = f"TRIN {t:.2f}"
        ab = row.get("above")
        if ab is not None:
            cur["breadth_weak"]["value"] = round(ab, 0)
            cur["breadth_weak"]["triggered"] = ab < (thr("breadth_weak") or 30)
            cur["breadth_weak"]["text"] = f"{ab:.0f}% 站上 MA20"
    for rid in cur:
        cur[rid]["enabled"] = enabled(rid)

    # 事件去重（同一规则同一日只保留一条）
    seen, uniq = set(), []
    for e in sorted(events, key=lambda x: x["date"], reverse=True):
        k = (e["rule"], e["date"], e["direction"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(e)

    rules = []
    for rid, meta in registry.DEFAULT_RULES.items():
        rules.append({
            "id": rid, "name": meta["name"], "desc": meta["desc"],
            "threshold": thr(rid), "editable": meta["editable"], "unit": meta.get("unit", ""),
            "enabled": enabled(rid), "current": cur[rid],
        })
    return {"rules": rules, "events": uniq[:40]}
