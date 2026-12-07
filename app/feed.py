# -*- coding: utf-8 -*-
"""日线抓取：东方财富为主源、腾讯为备用源，支持全量补齐与增量追加。

增量策略：以本地库最后一根 K 线日期为基准，向前多回看 12 个自然日（覆盖长假、停市），
只请求这一小段并合并写入；历史行原样保留，因此近 10 年数据始终完整。
东财对高频访问较敏感，失败时自动切换到腾讯接口，保证每天打开都能拿到最新交易日。
"""
import datetime
import json
import random
import threading
import time
import urllib.parse
import urllib.request

from . import registry, store

KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
TENCENT_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}
BEG = "20140101"        # 全量起点：多取一年多，确保"近 10 年"窗口完整
LOOKBACK_DAYS = 12      # 增量回看窗口
MAX_CONCURRENCY = 3     # 东财对并发较敏感，限制同时请求数
_sem = threading.Semaphore(MAX_CONCURRENCY)
_fetch_lock = threading.Lock()
LAST_SOURCE = {"em": 0, "tx": 0, "fail": 0}
_EM_BLOCK = [0.0]   # 东财被限流后短暂熔断，期间直接用备用源，避免每次刷新都空等重试
_EM_FAILS = [0]     # 连续失败计数，达 2 次即熔断


def _get(url, timeout=8, retries=2):
    last = None
    for i in range(retries):
        try:
            with _sem:
                time.sleep(i * 0.8 + random.uniform(0, 0.3))
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return json.loads(r.read().decode("utf-8", "ignore"))
        except Exception as e:  # 网络抖动 / 限流，退避重试
            last = e
            time.sleep(0.8 * (i + 1))
    raise last


def _since(code):
    """增量请求起点；本地没有数据时返回 None 表示全量。"""
    last = store.last_date(code)
    if not last:
        return None
    d = datetime.datetime.strptime(last, "%Y-%m-%d").date()
    return (d - datetime.timedelta(days=LOOKBACK_DAYS)).strftime("%Y%m%d")


def _days_since(code, default=1000):
    last = store.last_date(code)
    if not last:
        return default
    d = datetime.datetime.strptime(last, "%Y-%m-%d").date()
    return max(40, (datetime.date.today() - d).days + 20)


def _from_eastmoney(item, beg):
    qs = urllib.parse.urlencode({
        "secid": item["secid"], "klt": "101", "fqt": "1",
        "beg": beg, "end": "20500101",
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
    })
    d = (_get(KLINE_URL + "?" + qs, retries=1) or {}).get("data") or {}
    bars = []
    for k in (d.get("klines") or []):
        p = k.split(",")
        if len(p) < 7:
            continue
        try:
            bars.append({"date": p[0], "open": float(p[1]), "close": float(p[2]),
                         "high": float(p[3]), "low": float(p[4]),
                         "volume": float(p[5]), "amount": float(p[6])})
        except ValueError:
            continue
    if not bars:
        raise RuntimeError("东财空数据：" + item["code"])
    return bars, d.get("name") or item["name"]


def _from_tencent(item, count):
    """备用源。港股该接口只给成交额，按最近一根本地 K 线的 量/额 比例折算成交量。"""
    sym = item.get("tx")
    if not sym:
        raise RuntimeError("无备用代码：" + item["code"])
    u = TENCENT_URL + "?" + urllib.parse.urlencode({"param": f"{sym},day,,,{count},qfq"})
    data = _get(u)
    node = (data.get("data") or {}).get(sym) or {}
    arr = node.get("qfqday") or node.get("day") or []
    if not arr:
        raise RuntimeError("腾讯空数据：" + item["code"])
    ratio = 1.0
    if item["market"] == "港股":
        prev = store.get_bars(item["code"], 1)
        if prev and prev[0]["amount"] and prev[0]["volume"]:
            ratio = prev[0]["volume"] / prev[0]["amount"]
    bars = []
    for r in arr:
        try:
            f5 = float(r[5])
            bars.append({
                "date": r[0], "open": float(r[1]), "close": float(r[2]),
                "high": float(r[3]), "low": float(r[4]),
                "volume": f5 * ratio if item["market"] == "港股" else f5,
                "amount": f5 if item["market"] == "港股" else 0.0,
            })
        except (ValueError, IndexError):
            continue
    if not bars:
        raise RuntimeError("腾讯解析为空：" + item["code"])
    return bars, item["name"]


def fetch_index(item, full=False):
    """抓取单个指数日线并合并写入。返回 dict(total, new, last, src)。"""
    code = item["code"]
    since = None if full else _since(code)
    beg = since or BEG
    bars, name, src = None, item["name"], "em"
    if time.time() < _EM_BLOCK[0]:
        src = "tx"
        bars, name = _from_tencent(item, 1000 if full else _days_since(code))
    else:
        try:
            bars, name = _from_eastmoney(item, beg)
            _EM_BLOCK[0], _EM_FAILS[0] = 0.0, 0
        except Exception:
            with _fetch_lock:
                _EM_FAILS[0] += 1
                if _EM_FAILS[0] >= 2:
                    _EM_BLOCK[0] = time.time() + 600   # 10 分钟内改用备用源
            src = "tx"
            bars, name = _from_tencent(item, 1000 if full else _days_since(code))
    total, new = store.upsert_bars(code, name, bars)
    with _fetch_lock:
        LAST_SOURCE[src] = LAST_SOURCE.get(src, 0) + 1
    return {"total": total, "new": new, "last": bars[-1]["date"], "src": src}


def refresh(codes=None, progress=None, full=False):
    """并发刷新若干指数（默认增量）。

    返回 {code: {"new": int, "total": int, "last": "YYYY-MM-DD", "src": "em|tx"}}，失败为 {"error": str}。
    """
    targets = [registry.BY_CODE[c] for c in codes] if codes else registry.INDICES
    result = {}
    lock = threading.Lock()

    def work(it):
        try:
            r = fetch_index(it, full=full)
            with lock:
                result[it["code"]] = r
        except Exception as e:
            with lock:
                result[it["code"]] = {"error": str(e)}
        if progress:
            progress(it["code"], result.get(it["code"]))

    threads = [threading.Thread(target=work, args=(it,), daemon=True) for it in targets]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    return result


def ensure_data():
    """启动时确保本地有数据；缺失的指数全量补抓。"""
    store.init_db()
    have = {m["code"]: m for m in store.all_meta()}
    missing = [i for i in registry.INDICES if i["code"] not in have or have[i["code"]]["rows"] < 200]
    if missing:
        refresh([i["code"] for i in missing], full=True)
    return {m["code"]: m for m in store.all_meta()}
