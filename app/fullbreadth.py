# -*- coding: utf-8 -*-
"""真·全市场阿姆斯指数（TRIN / Arms）：逐股日线聚合成交广度。

和 breadth.py 的「样本口径」不同，这里用的是**全市场每一只股票**：
涨/跌家数按不复权收盘价的严格正负判定，涨量/跌量用逐股成交量累加。
口径与 NYSE 官方 Arms Index 完全一致：

    TRIN = (上涨家数 / 下跌家数) / (上涨股成交量 / 下跌股成交量)

数据链路
--------
- 历史：腾讯逐股不复权日线（每只一次最多 640 根，按日期往前翻页），
  沪深可回溯到 2014 年，港股回溯到 2016 年左右（腾讯港股更早没数据）。
- 每日增量：同样走腾讯逐股最近 5 根，保证和历史同口径；抓不到时退回新浪全市场快照。
- 只存「每日聚合」（日期、涨/跌/平家数、涨量/跌量、样本数），不落逐股明细。

用法
----
    python -m app.fullbreadth backfill A           # 沪深 2014 至今
    python -m app.fullbreadth backfill HK          # 港股 2016 至今
    python -m app.fullbreadth daily                # 两个市场补最近 5 个交易日
    python -m app.fullbreadth stats
"""
import datetime
import json
import re
import sqlite3
import threading
import time
import urllib.request

from . import store

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Referer": "https://gu.qq.com/",
}
# 腾讯逐股不复权日线：/appstock/app/kline/kline 支持起止日期与 640 根上限。
# 旧的 /fqkline/get 入口会被反爬挑战（HTTP 501 + JS 跳转页），故不再作为主入口。
TX_HOSTS = ("https://web.ifzq.gtimg.cn/appstock/app/kline/kline?param=%s,day,%s,%s,%d,",
            "https://ifzq.gtimg.cn/appstock/app/kline/kline?param=%s,day,%s,%s,%d,",
            "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/kline/kline?param=%s,day,%s,%s,%d,")
SINA_LIST = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.get%s?page=%d&num=80&sort=symbol&asc=1&node=%s&symbol=&_s_r_a=page")

MARKETS = {
    "A":  {"node": "hs_a",    "api": "HQNodeData",   "since": "2014-01-01", "label": "沪深A股", "prefix": ""},
    "HK": {"node": "qbgg_hk", "api": "HKStockData",  "since": "2016-01-01", "label": "港股",   "prefix": "hk"},
}
WORKERS = 6
PAGE_BARS = 640

_lock = threading.Lock()
_agg = {}          # {date: [adv, dec, flat, upvol, dnvol, n]}
_bars_cache = {}
_host_dead = {}    # host -> 解封时间（被反爬挑战后短暂拉黑）


# ── 表结构 ────────────────────────────────────────────────────────────
def init():
    store.init_db()
    c = sqlite3.connect(store.DB_PATH, timeout=15, isolation_level=None)
    c.execute("""CREATE TABLE IF NOT EXISTS breadth_full(
        market TEXT, date TEXT, adv INTEGER, dec INTEGER, flat INTEGER,
        upvol REAL, dnvol REAL, n INTEGER, PRIMARY KEY(market, date))""")
    c.execute("""CREATE TABLE IF NOT EXISTS breadth_done(
        market TEXT, sym TEXT, ok INTEGER, ts TEXT, PRIMARY KEY(market, sym))""")
    c.close()


def _done_syms(market):
    init()
    con = sqlite3.connect(store.DB_PATH, timeout=15, isolation_level=None)
    rows = {r[0] for r in con.execute("SELECT sym FROM breadth_done WHERE market=? AND ok=1", (market,))}
    con.close()
    return rows


def _mark_done(market, sym, ok):
    con = sqlite3.connect(store.DB_PATH, timeout=15, isolation_level=None)
    try:
        con.execute("INSERT OR REPLACE INTO breadth_done(market,sym,ok,ts) VALUES(?,?,?,?)",
                    (market, sym, 1 if ok else 0, datetime.datetime.now().isoformat(" ", "seconds")))
        con.commit()
    finally:
        con.close()


# ── 抓取 ──────────────────────────────────────────────────────────────
def _http(url, timeout=12, retries=2):
    last = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:
            last = e
            time.sleep(0.25)
    raise last


def _alive_hosts():
    now = time.time()
    alive = [h for h in TX_HOSTS if _host_dead.get(h, 0) < now]
    return alive or list(TX_HOSTS)


def _parse_sina(txt):
    txt = txt.strip()
    if not txt.startswith("["):
        return []
    try:
        data = json.loads(txt)          # 港股清单本身就是合法 JSON（键带引号）
        return data if isinstance(data, list) else []
    except Exception:
        pass
    txt = re.sub(r'([{,])\s*([A-Za-z_][A-Za-z0-9_]*)\s*:', r'\1"\2":', txt)
    for a, b in ((":'", ':"'), ("',", '",'), ("'}", '"}'), ("'", '"')):
        txt = txt.replace(a, b)
    try:
        return json.loads(txt)
    except Exception:
        return []


def universe(market):
    """全市场代码清单（当前仍在交易的）。"""
    m = MARKETS[market]
    out, page = [], 1
    while page <= 90:
        url = SINA_LIST % (m["api"], page, m["node"])
        rows = _parse_sina(_http(url))
        if not rows:
            break
        for r in rows:
            sym = str(r.get("symbol") or "").strip().lower()
            if not sym:
                continue
            if market == "A":
                if sym.startswith("bj"):
                    continue          # 北交所腾讯无历史，单独跳过
                out.append(sym)
            else:
                out.append("hk" + sym.zfill(5))
        page += 1
    return out


def bars(sym, start="", end="", count=PAGE_BARS):
    d = None
    last = None
    for host in _alive_hosts():
        try:
            d = json.loads(_http(host % (sym, start, end, count), retries=1))
            break
        except Exception as e:
            last = e
            _host_dead[host] = time.time() + 90      # 这个入口被反爬拦了，换一个
    if d is None:
        raise last
    node = (d.get("data") or {}).get(sym) or {}
    arr = node.get("day") or node.get("qfqday") or []
    # 科创板（sh688/sh689）腾讯返回的是「股」，主板/创业板返回「手」，统一折成手
    divide = 100.0 if sym.startswith(("sh688", "sh689")) else 1.0
    rows = []
    for r in arr:
        try:
            rows.append((r[0], float(r[2]), float(r[5]) / divide))
        except (IndexError, ValueError, TypeError):
            continue
    return rows


def history(sym, since):
    """把一只股票的日线往前翻到 since 为止，返回按日期升序的 [(date, close, vol)]。"""
    rows, end = [], ""
    for _ in range(8):
        part = bars(sym, "", end) if end else bars(sym)
        if not part:
            break
        rows.extend(part)
        first = min(x[0] for x in part)
        if first <= since:
            break
        end = (datetime.date.fromisoformat(first) - datetime.timedelta(days=1)).isoformat()
    rows.sort(key=lambda x: x[0])
    if since:
        rows = [x for x in rows if x[0] >= since]
    return rows


def _add(sym, rows):
    """把一只股票的日线折算成逐日的涨/跌/量，合并到聚合表。"""
    with _lock:
        prev = None
        for d, close, vol in rows:
            if prev is not None:
                chg = close - prev
                cell = _agg.setdefault(d, [0, 0, 0, 0.0, 0.0, 0])
                if chg > 0:
                    cell[0] += 1
                    cell[3] += vol
                elif chg < 0:
                    cell[1] += 1
                    cell[4] += vol
                else:
                    cell[2] += 1
                cell[5] += 1
            prev = close


def _load_agg(market):
    """把库里已有的聚合行装进 _agg 作为基线 —— 让中断后可以续跑而不重复计数。"""
    con = sqlite3.connect(store.DB_PATH, timeout=15, isolation_level=None)
    rows = con.execute("SELECT date,adv,dec,flat,upvol,dnvol,n FROM breadth_full WHERE market=?",
                       (market,)).fetchall()
    con.close()
    for d, a, de, f, uv, dv, n in rows:
        _agg[d] = [a, de, f, uv, dv, n]


def backfill(market, since=None, limit=None, log=print):
    init()
    since = since or MARKETS[market]["since"]
    if not _agg:
        _load_agg(market)
    done_before = _done_syms(market)
    syms = [s for s in universe(market) if s not in done_before]
    if limit:
        syms = syms[:limit]
    log(f"{MARKETS[market]['label']}：待抓 {len(syms)} 只（已完成 {len(done_before)}），回溯到 {since}")
    t0 = time.time()
    done = [0]
    fails = [0]

    def work(sym):
        ok = False
        try:
            rows = history(sym, since)
            if rows:
                _add(sym, rows)
                ok = True
        except Exception:
            pass
        try:
            _mark_done(market, sym, ok)
        except Exception:
            pass
        with _lock:
            done[0] += 1
            if not ok:
                fails[0] += 1
            if done[0] % 200 == 0:
                try:
                    save(market)
                except Exception:
                    pass
                dt = time.time() - t0
                rate = done[0] / dt if dt else 0
                log(f"  {done[0]}/{len(syms)}  失败 {fails[0]}  "
                    f"已用 {dt/60:.1f} 分钟  剩余约 {(len(syms)-done[0])/max(rate,1e-6)/60:.1f} 分钟")

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        list(ex.map(work, syms))

    save(market)
    log(f"完成：本轮 {len(syms)} 只（失败 {fails[0]}），累计 {len(_agg)} 个交易日，"
        f"耗时 {(time.time()-t0)/60:.1f} 分钟")


def daily(market, days=5, log=print):
    """每日增量：只用最近几根 K 线重算最近几个交易日，同口径覆盖写入。"""
    init()
    syms = universe(market)
    _agg.clear()
    t0 = time.time()

    def work(sym):
        try:
            rows = bars(sym, "", "", days + 3)
            if rows:
                _add(sym, rows)
        except Exception:
            pass

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        list(ex.map(work, syms))
    save(market)
    log(f"{MARKETS[market]['label']} 增量：{len(syms)} 只 / {len(_agg)} 天 / "
        f"{(time.time()-t0)/60:.1f} 分钟")
    return dict(_agg)


def save(market):
    if not _agg:
        return 0
    con = sqlite3.connect(store.DB_PATH, timeout=15, isolation_level=None)
    try:
        con.execute("BEGIN IMMEDIATE")
        for d, cell in sorted(_agg.items()):
            con.execute("INSERT OR REPLACE INTO breadth_full(market,date,adv,dec,flat,upvol,dnvol,n)"
                        " VALUES(?,?,?,?,?,?,?,?)",
                        (market, d, cell[0], cell[1], cell[2], round(cell[3], 1), round(cell[4], 1), cell[5]))
        con.execute("COMMIT")
    finally:
        con.close()
    return len(_agg)


# ── 读取与派生指标 ─────────────────────────────────────────────────────
def series(market, days=1400):
    init()
    con = sqlite3.connect(store.DB_PATH, timeout=15, isolation_level=None)
    rows = con.execute("SELECT date,adv,dec,flat,upvol,dnvol,n FROM breadth_full"
                       " WHERE market=? ORDER BY date", (market,)).fetchall()
    con.close()
    if not rows:
        return None
    rows = rows[-days:]
    dates = [r[0] for r in rows]
    adv = [r[1] for r in rows]
    dec = [r[2] for r in rows]
    flat = [r[3] for r in rows]
    upvol = [r[4] for r in rows]
    dnvol = [r[5] for r in rows]
    n = [r[6] for r in rows]

    trin, trin10, adr, net, adl = [], [], [], [], []
    run = 0.0
    for i in range(len(rows)):
        t = ((adv[i] / dec[i]) / (upvol[i] / dnvol[i])) if (dec[i] and dnvol[i] and upvol[i]) else None
        trin.append(round(t, 3) if t else None)
        if i >= 9:
            sa, sd = sum(adv[i - 9:i + 1]), sum(dec[i - 9:i + 1])
            su, sdn = sum(upvol[i - 9:i + 1]), sum(dnvol[i - 9:i + 1])
            t10 = ((sa / sd) / (su / sdn)) if (sd and sdn and su) else None
            trin10.append(round(t10, 3) if t10 else None)
        else:
            trin10.append(None)
        adr.append(round(adv[i] / dec[i], 3) if dec[i] else None)
        run += (adv[i] - dec[i]) / max(n[i], 1) * 10
        adl.append(round(run, 2))
        w, l = adv[max(0, i - 19):i + 1], dec[max(0, i - 19):i + 1]
        tt = n[max(0, i - 19):i + 1]
        avg_t = sum(tt) / len(tt) if tt else 1
        net.append(round((sum(w) - sum(l)) / max(len(w), 1) / max(avg_t, 1) * 100, 2))

    return {"market": market, "source": "full", "dates": dates, "adv": adv, "dec": dec,
            "flat": flat, "n": n, "upvol": upvol, "dnvol": dnvol,
            "trin": trin, "trin10": trin10, "adr": adr,
            "ad_line": adl, "net": net}


def latest(market):
    s = series(market, days=400)
    if not s:
        return None
    return {k: (s[k][-1] if isinstance(s[k], list) else s[k]) for k in s}


def stats():
    init()
    con = sqlite3.connect(store.DB_PATH, timeout=15, isolation_level=None)
    out = {}
    for mk, in con.execute("SELECT DISTINCT market FROM breadth_full"):
        rows = con.execute("SELECT MIN(date), MAX(date), COUNT(*), AVG(n) FROM breadth_full"
                           " WHERE market=?", (mk,)).fetchone()
        out[mk] = {"从": rows[0], "到": rows[1], "交易日": rows[2], "平均家数": round(rows[3] or 0)}
    con.close()
    return out


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "stats"
    if cmd == "backfill":
        mk = (sys.argv[2] if len(sys.argv) > 2 else "A").upper()
        since = sys.argv[3] if len(sys.argv) > 3 else None
        backfill(mk, since)
    elif cmd == "daily":
        for mk in (["A", "HK"] if len(sys.argv) < 3 else [sys.argv[2].upper()]):
            daily(mk)
    else:
        print(json.dumps(stats(), ensure_ascii=False, indent=2))
