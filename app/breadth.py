# -*- coding: utf-8 -*-
"""市场宽度与阿姆斯指数（TRIN / Arms Index）。

历史序列：优先用**全市场逐股聚合**（app/fullbreadth.py，沪深约 5200 只、港股约 2600 只，
逐日统计真实涨/跌家数与涨/跌成交量，与 NYSE 官方 Arms 口径一致）。
没有逐股数据时（美股）退回核心指数样本口径，界面会标明「样本 / 全市场」。
MA20 上方比例始终用核心指数样本（逐股 MA20 不在按日聚合表里）。
"""
import datetime
import json
import os
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import store

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP_PATH = os.path.join(BASE_DIR, "data", "breadth.json")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}
CLIST = ("https://push2.eastmoney.com/api/qt/clist/get?pn=%d&pz=100&po=1&np=1&fltt=2&invt=2"
         "&fid=f3&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23&fields=f3,f6")
ULIST = ("https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&fields=f2,f3,f6,f104,f105,f106"
         "&secids=1.000001,0.399001")
MARKET_CODES = {
    "A股": ["000001", "399001", "000300", "000905", "399006"],
    "港股": ["HSI", "HSTECH"],
    "美股": ["DJIA", "NDX", "SPX"],
}
_cache = {}
_snap_lock = threading.Lock()


# ---------------- 历史序列（核心指数样本） ----------------
def _load(code):
    bars = store.get_bars(code)
    return [b["date"] for b in bars], [float(b["close"]) for b in bars], [float(b["volume"] or 0) for b in bars]


def _align(dates_i, dates_s, vals):
    """把序列前向填充到 dates_i 上。"""
    import bisect
    out, j = [], 0
    n = len(dates_s)
    for d in dates_i:
        j = bisect.bisect_right(dates_s, d, max(j, 0)) - 1
        out.append(vals[j] if j >= 0 else None)
    return out


def market_series(market):
    codes = MARKET_CODES.get(market) or []
    if not codes:
        return None
    dates, closes, vols = [], {}, {}
    for code in codes:
        d, c, v = _load(code)
        if len(d) < 60:
            continue
        if not dates:
            dates = d
        closes[code] = _align(dates, d, c)
        vols[code] = _align(dates, d, v)
    if not dates:
        return None
    key = (market, dates[-1], tuple(len(closes[c]) for c in closes))
    if key in _cache:
        return _cache[key]

    n = len(dates)
    # 各指数的 20 日均量（前向填充后的量），用于把不同单位归一
    rel = {}
    for code, vv in vols.items():
        ma, out = [], []
        for i in range(n):
            if vv[i] is None:
                out.append(None); continue
            ma.append(vv[i])
            if len(ma) > 20:
                ma.pop(0)
            avg = sum(ma) / len(ma)
            out.append(vv[i] / avg if avg else 1.0)
        rel[code] = out

    # 各指数 MA20（收盘）
    ma20s = {}
    for code, cc in closes.items():
        out, buf = [], []
        for i in range(n):
            if cc[i] is None:
                out.append(None); continue
            buf.append(cc[i])
            if len(buf) > 20:
                buf.pop(0)
            out.append(sum(buf) / len(buf))
        ma20s[code] = out

    adv, dec, flat = [], [], []
    upw, dnw = [], []
    above, total_idx = [], []
    for i in range(n):
        a = d = f = 0
        uw = dw = 0.0
        ab = tot = 0
        for code in closes:
            cc, vv = closes[code], vols[code]
            if i == 0 or cc[i] is None or cc[i - 1] is None:
                continue
            tot += 1
            chg = cc[i] / cc[i - 1] - 1 if cc[i - 1] else 0
            w = rel[code][i] or 0.0
            if chg > 0.0002:
                a += 1; uw += w
            elif chg < -0.0002:
                d += 1; dw += w
            else:
                f += 1
            m20 = ma20s[code][i]
            if m20 and cc[i] > m20:
                ab += 1
        adv.append(a); dec.append(d); flat.append(f)
        upw.append(uw); dnw.append(dw)
        above.append(ab / tot * 100 if tot else None)
        total_idx.append(tot)

    trin, trin10, adr, adl = [], [], [], []
    for i in range(n):
        a, d = adv[i], dec[i]
        uw, dw = upw[i], dnw[i]
        # +0.5 平滑，避免样本少时出现 0 或除零
        t = ((a + 0.5) / (d + 0.5)) / ((uw + 0.5) / (dw + 0.5))
        trin.append(min(4.0, max(0.25, t)))
        if i >= 9:
            sa = sum(adv[i - 9:i + 1]); sd = sum(dec[i - 9:i + 1])
            su = sum(upw[i - 9:i + 1]); sdn = sum(dnw[i - 9:i + 1])
            t10 = ((sa + 0.5) / (sd + 0.5)) / ((su + 0.5) / (sdn + 0.5))
            trin10.append(min(4.0, max(0.25, t10)))
        else:
            trin10.append(None)
        adr.append(round((a + 0.5) / (d + 0.5), 3))
        adl.append((a - d))

    # 净广度累计线（以样本数归一，-100~100 的累计）
    cum, run = [], 0.0
    for i in range(n):
        t = total_idx[i] or 1
        run += (adv[i] - dec[i]) / t * 10
        cum.append(round(run, 3))

    # 净广度 20 日均（连续化的宽度读数，-100~100）
    net = []
    for i in range(n):
        w = adv[max(0, i - 19):i + 1]
        l = dec[max(0, i - 19):i + 1]
        tt = total_idx[max(0, i - 19):i + 1]
        avg_t = (sum(tt) / len(tt)) if tt else 1
        net.append(round((sum(w) - sum(l)) / max(1, len(w)) / max(avg_t, 1) * 100, 2))

    out = {"market": market, "dates": dates, "codes": list(closes),
           "adv": adv, "dec": dec, "flat": flat,
           "trin": [round(x, 3) if x is not None else None for x in trin],
           "trin10": [round(x, 3) if x is not None else None for x in trin10],
           "adr": [round(x, 3) for x in adr],
           "ad_line": cum, "net": net, "above_ma20": above, "samples": total_idx,
           "updated": dates[-1], "source": "sample"}
    out = _merge_full(market, out)
    _cache[key] = out
    return out


def _merge_full(market, sample):
    """用全市场逐股聚合（fullbreadth）替换样本口径的 TRIN/ADR/净广度。

    只有 A 股 / 港股有全市场逐股数据；美股（NYSE 全市场量能拿不到）继续用样本口径。
    above_ma20 仍来自样本指数（全市场口径需要逐股 MA20，按日聚合表里没有）。
    """
    if market not in ("A股", "港股"):
        return sample
    try:
        from . import fullbreadth
        full = fullbreadth.series("A" if market == "A股" else "HK", days=1600)
    except Exception:
        return sample
    if not full or len(full["dates"]) < 60:
        return sample
    try:
        gap = abs((datetime.date.fromisoformat(full["dates"][-1])
                   - datetime.date.fromisoformat(sample["updated"])).days)
    except Exception:
        gap = 0
    if gap > 20:
        return sample
    above_map = {d: a for d, a in zip(sample["dates"], sample["above_ma20"])}
    out = dict(sample)
    out.update({
        "dates": full["dates"],
        "adv": full["adv"], "dec": full["dec"], "flat": full["flat"],
        "trin": full["trin"], "trin10": full["trin10"], "adr": full["adr"],
        "ad_line": full["ad_line"], "net": full["net"],
        "above_ma20": [above_map.get(d) for d in full["dates"]],
        "samples": full["n"],
        "source": "full",
        "updated": full["dates"][-1],
    })
    return out


def latest(market):
    s = market_series(market)
    if not s:
        return None
    i = len(s["dates"]) - 1
    return {
        "date": s["dates"][i], "adv": s["adv"][i], "dec": s["dec"][i], "flat": s["flat"][i],
        "trin": s["trin"][i], "trin10": s["trin10"][i], "adr": s["adr"][i],
        "above_ma20": s["above_ma20"][i], "samples": s["samples"][i],
    }


def score(market):
    """0–1 的宽度得分：TRIN10 越低、MA20 上方比例越高越偏多。"""
    import math
    s = latest(market)
    if not s:
        return None
    parts = []
    if s["trin10"]:
        parts.append((0.5 - 0.5 * math.tanh(math.log(max(s["trin10"], 1e-3)) / 0.18), 0.6))
    if s["above_ma20"] is not None:
        parts.append((min(1.0, max(0.0, s["above_ma20"] / 100)), 0.4))
    if not parts:
        return None
    tot = sum(w for _, w in parts)
    return sum(v * w for v, w in parts) / tot


# ---------------- A 股全市场快照（1 次请求） ----------------
def _page(pn, retries=2):
    for _ in range(retries):
        try:
            req = urllib.request.Request(CLIST % pn, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=12) as r:
                d = json.loads(r.read().decode("utf-8", "ignore"))
            data = d.get("data") or {}
            return data.get("total") or 0, data.get("diff") or []
        except Exception:
            time.sleep(0.3)
    return 0, []


def _deep_scan():
    """逐页扫描全市场（需要涨跌成交量拆分时用）。东财有 IP 频控，通常只有前几页能通。"""
    total, first = _page(1)
    if not total:
        return None
    rows, ok = list(first), True
    pages = min((total + 99) // 100, 80)
    for pn in range(2, pages + 1):
        _, diff = _page(pn, retries=1)
        if not diff:
            ok = False
            break
        rows.extend(diff)
    if not ok or len(rows) < total * 0.7:
        return None
    adv = dec = flat = 0
    ua = da = 0.0
    for r in rows:
        chg = r.get("f3") or 0
        amt = r.get("f6") or 0
        if chg > 0:
            adv += 1; ua += amt
        elif chg < 0:
            dec += 1; da += amt
        else:
            flat += 1
    return {"adv": adv, "dec": dec, "flat": flat, "rows": len(rows), "total": total,
            "trin": round((adv / max(dec, 1)) / (ua / max(da, 1e-9)), 3) if ua > 0 and da > 0 else None}


def snapshot_a(force=False, deep=False):
    """A 股全市场涨跌家数（上证 + 深证，约 5300 只），1 次请求即可。
    deep=True 时额外尝试逐页扫描，取得全市场量能拆分（全市场口径 TRIN）；
    东财对分页有 IP 频控，默认不做，避免拖慢启动。"""
    today = store.last_date("000001") or time.strftime("%Y-%m-%d")
    store_snap = _read_snap()
    old = store_snap.get(today)
    if old and not force and time.time() - old.get("ts", 0) < 1800:
        return old
    try:
        req = urllib.request.Request(ULIST, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=12) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
        rows = (d.get("data") or {}).get("diff") or []
    except Exception:
        return old
    adv = sum((r.get("f104") or 0) for r in rows)
    dec = sum((r.get("f105") or 0) for r in rows)
    flat = sum((r.get("f106") or 0) for r in rows)
    if adv + dec + flat < 1000:
        return old
    amt = sum((r.get("f6") or 0) for r in rows) / 1e8
    snap = {"date": today, "ts": time.time(), "adv": adv, "dec": dec, "flat": flat,
            "rows": adv + dec + flat, "amt": round(amt, 0),
            "adr": round((adv + 0.5) / (dec + 0.5), 3), "trin": old and old.get("trin")}
    deep = _deep_scan() if deep else None
    if deep:
        snap.update({k: deep[k] for k in ("trin", "rows") if deep.get(k) is not None})
        if deep.get("adv"):
            snap.update({"adv": deep["adv"], "dec": deep["dec"], "flat": deep["flat"],
                         "adr": round((deep["adv"] + 0.5) / (deep["dec"] + 0.5), 3)})
    with _snap_lock:
        store_snap[today] = snap
        cutoff = time.time() - 900 * 86400
        for k in [k for k, v in store_snap.items() if v.get("ts", 0) < cutoff]:
            store_snap.pop(k, None)
        _write_snap(store_snap)
    return snap


def _read_snap():
    try:
        with open(SNAP_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _write_snap(d):
    try:
        os.makedirs(os.path.dirname(SNAP_PATH), exist_ok=True)
        with open(SNAP_PATH, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
    except Exception:
        pass


def snap_history(n=400):
    d = _read_snap()
    keys = sorted(d)[-n:]
    return [{"date": k, "trin": d[k].get("trin"), "adv": d[k].get("adv"), "dec": d[k].get("dec")} for k in keys]


def aligned(market, dates):
    """把宽度序列按日期对齐到给定交易日列表（用于预警与指标矩阵）。"""
    s = market_series(market)
    if not s:
        return None
    idx = {d: i for i, d in enumerate(s["dates"])}
    out = []
    for d in dates:
        j = idx.get(d)
        out.append(None if j is None else {
            "trin": s["trin"][j], "trin10": s["trin10"][j],
            "adr": s["adr"][j], "above": s["above_ma20"][j], "samples": s["samples"][j],
        })
    return out


def payload(code, days=1300):
    from . import registry
    meta = registry.BY_CODE.get(code) or {}
    market = meta.get("market") or "A股"
    s = market_series(market)
    if not s:
        return None
    n = len(s["dates"])
    start = max(0, n - days)
    snap = None
    if market == "A股":
        snap = _read_snap().get(store.last_date("000001") or time.strftime("%Y-%m-%d"))
    return {
        "market": market, "codes": s["codes"], "samples_now": s["samples"][-1],
        "dates": s["dates"][start:],
        "trin": s["trin"][start:], "trin10": s["trin10"][start:],
        "above": s["above_ma20"][start:], "net": s["net"][start:],
        "ad_line": s["ad_line"][start:],
        "adv": s["adv"][start:], "dec": s["dec"][start:],
        "latest": latest(market), "score": score(market),
        "snapshot": snap,
        "source": s.get("source", "sample"),
        "content": "全市场" if s.get("source") == "full" else "指数样本",
        "span": [s["dates"][start], s["dates"][-1]],
    }


def invalidate():
    _cache.clear()
