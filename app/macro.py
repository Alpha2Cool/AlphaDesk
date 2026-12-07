# -*- coding: utf-8 -*-
"""跨资产数据源：商品（新浪外盘期货）、波动率（CBOE）、美债收益率（美国财政部）。

统一写入 market.db 的 bars 表，与指数共用存储与增量逻辑。
"""
import datetime
import json
import threading
import urllib.parse
import urllib.request

from . import store

SINA_URL = ("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20t=/"
            "GlobalFuturesService.getGlobalFuturesDailyKLine?symbol=%s")
CBOE_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/%s"
UST_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
           "daily-treasury-rates.csv/%d/all?type=daily_treasury_yield_curve"
           "&field_tdr_date_value=%d&page&_format=csv")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Referer": "https://finance.sina.com.cn",
}

MACRO = [
    {"code": "GOLD",   "name": "COMEX 黄金", "short": "黄金",  "unit": "美元/盎司", "src": "sina", "symbol": "GC", "kind": "商品"},
    {"code": "OIL",    "name": "WTI 原油",   "short": "原油",  "unit": "美元/桶",  "src": "sina", "symbol": "CL", "kind": "商品"},
    {"code": "SILVER", "name": "COMEX 白银", "short": "白银",  "unit": "美元/盎司", "src": "sina", "symbol": "SI", "kind": "商品"},
    {"code": "COPPER", "name": "COMEX 铜",   "short": "铜",    "unit": "美分/磅",  "src": "sina", "symbol": "HG", "kind": "商品"},
    {"code": "NATGAS", "name": "NYMEX 天然气", "short": "天然气", "unit": "美元",     "src": "sina", "symbol": "NG", "kind": "商品"},
    {"code": "VIX",    "name": "VIX 波动率",  "short": "VIX",   "unit": "点",       "src": "cboe", "file": "VIX_History.csv",    "kind": "波动率"},
    {"code": "VVIX",   "name": "VVIX 波动之波动", "short": "VVIX", "unit": "点",    "src": "cboe", "file": "VVIX_History.csv",   "kind": "波动率"},
    {"code": "VIX9D",  "name": "VIX9D 短端波动", "short": "VIX9D", "unit": "点",    "src": "cboe", "file": "VIX9D_History.csv",  "kind": "波动率"},
    {"code": "OVX",    "name": "OVX 原油波动率", "short": "OVX",  "unit": "点",      "src": "cboe", "file": "OVX_History.csv",    "kind": "波动率"},
    {"code": "GVZ",    "name": "GVZ 黄金波动率", "short": "GVZ",  "unit": "点",      "src": "cboe", "file": "GVZ_History.csv",    "kind": "波动率"},
    {"code": "US10Y",  "name": "美债 10 年收益率", "short": "10Y", "unit": "%",      "src": "ust",  "col": "10 Yr", "kind": "利率"},
    {"code": "US2Y",   "name": "美债 2 年收益率",  "short": "2Y",  "unit": "%",      "src": "ust",  "col": "2 Yr",  "kind": "利率"},
]
BY_CODE = {m["code"]: m for m in MACRO}
_fetch_lock = threading.Lock()
BUSY = threading.Event()      # 全量加载期间跳过增量，避免重复抓取


def _get(url, timeout=18, retries=2):
    last = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:
            last = e
    raise last


def _from_sina(item):
    txt = _get(SINA_URL.replace("%s", urllib.parse.quote(item["symbol"]), 1))
    a, b = txt.find("["), txt.rfind("]")
    if a < 0 or b <= a:
        raise RuntimeError("新浪无数据：" + item["code"])
    rows = json.loads(txt[a:b + 1])
    bars = []
    for r in rows:
        try:
            bars.append({"date": r["date"], "open": float(r["open"]), "high": float(r["high"]),
                         "low": float(r["low"]), "close": float(r["close"]),
                         "volume": 0.0, "amount": 0.0})
        except (KeyError, ValueError, TypeError):
            continue
    if not bars:
        raise RuntimeError("新浪解析为空：" + item["code"])
    return bars


def _us_date(s):
    """MM/DD/YYYY -> YYYY-MM-DD"""
    m, d, y = s.strip().split("/")
    return f"{int(y):04d}-{int(m):02d}-{int(d):02d}"


def _from_cboe(item):
    txt = _get(CBOE_URL % item["file"])
    lines = [x for x in txt.strip().splitlines() if x.strip()]
    if not lines:
        raise RuntimeError("CBOE 返回为空")
    hdr = [h.strip() for h in lines[0].split(",")]
    idx = hdr.index("CLOSE") if "CLOSE" in hdr else 1
    bars = []
    for ln in lines[1:]:
        parts = ln.split(",")
        if len(parts) <= idx:
            continue
        try:
            c = float(parts[idx])
            dt = _us_date(parts[0])
            o = float(parts[1]) if len(parts) > 4 else c
            h = float(parts[2]) if len(parts) > 4 else c
            l = float(parts[3]) if len(parts) > 4 else c
        except ValueError:
            continue
        bars.append({"date": dt, "open": o, "high": h, "low": l, "close": c,
                     "volume": 0.0, "amount": 0.0})
    if not bars:
        raise RuntimeError("CBOE 解析为空：" + item["code"])
    return bars


def _from_ust(item, years=None):
    now = datetime.date.today()
    years = years or list(range(now.year - 11, now.year + 1))
    bars = []
    for y in years:
        try:
            txt = _get(UST_URL % (y, y))
        except Exception:
            continue
        lines = [x for x in txt.strip().splitlines() if x.strip()]
        if not lines:
            continue
        hdr = [h.strip().strip('"') for h in lines[0].split(",")]
        if item["col"] not in hdr:
            continue
        idx = hdr.index(item["col"])
        for ln in lines[1:]:
            parts = ln.split(",")
            if len(parts) <= idx or not parts[idx].strip():
                continue
            try:
                c = float(parts[idx])
                dt = _us_date(parts[0])
            except ValueError:
                continue
            bars.append({"date": dt, "open": c, "high": c, "low": c, "close": c,
                         "volume": 0.0, "amount": 0.0})
    if not bars:
        raise RuntimeError("财政部解析为空：" + item["code"])
    return sorted(bars, key=lambda b: b["date"])


def fetch_macro(item, tail=False):
    if item["src"] == "sina":
        bars = _from_sina(item)
    elif item["src"] == "cboe":
        bars = _from_cboe(item)
    else:
        now = datetime.date.today()
        bars = _from_ust(item, years=[now.year - 1, now.year] if tail else None)
    total, new = store.upsert_bars(item["code"], item["name"], bars)
    return {"total": total, "new": new, "last": bars[-1]["date"], "src": item["src"]}


def refresh_macro(codes=None, progress=None, tail=True):
    if BUSY.is_set():
        return {}
    targets = [BY_CODE[c] for c in codes] if codes else MACRO
    result = {}
    lock = threading.Lock()

    def work(it):
        try:
            r = fetch_macro(it, tail=tail)
        except Exception as e:
            r = {"error": str(e)[:80]}
        with lock:
            result[it["code"]] = r
        if progress:
            progress(it["code"], r)

    ths = [threading.Thread(target=work, args=(it,), daemon=True) for it in targets]
    for t in ths:
        t.start()
    for t in ths:
        t.join(timeout=90)
    return result


def ensure_macro():
    """首启补全历史（后台执行），之后只做增量。"""
    store.init_db()
    BUSY.set()
    try:
        for it in MACRO:
            if store.bar_count(it["code"]) < 200:
                try:
                    fetch_macro(it)
                except Exception:
                    pass
    finally:
        BUSY.clear()
    return {m["code"]: store.bar_count(m["code"]) for m in MACRO}
