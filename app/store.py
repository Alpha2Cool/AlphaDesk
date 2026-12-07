# -*- coding: utf-8 -*-
"""SQLite 行情缓存 + JSON 预警配置。纯标准库实现。

并发策略：读操作每次开一个临时只读连接（WAL 下读写互不阻塞，开销 < 0.2ms），
写操作由 _write_lock 串行化并立即提交，避免早期"共享单连接"在多线程下
出现的长时间阻塞问题。
"""
import json
import os
import sqlite3
import threading

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "market.db")
CONF_PATH = os.path.join(DATA_DIR, "alerts.json")

_write_lock = threading.Lock()

# 内存缓存：进程内只读一次库，之后所有指标计算都走内存，
# 请求路径上不再反复开库，彻底避开刷新写入期间读写争抢。
_cache_lock = threading.Lock()
_bars_cache = {}   # code -> [bar dict, ...]
_meta_cache = {}   # code -> meta dict | None


def cache_clear(code=None):
    with _cache_lock:
        if code is None:
            _bars_cache.clear()
            _meta_cache.clear()
        else:
            _bars_cache.pop(code, None)
            _meta_cache.pop(code, None)


def _open(readonly=False):
    os.makedirs(DATA_DIR, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False, isolation_level=None)
    c.execute("PRAGMA busy_timeout=15000")
    return c


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("""CREATE TABLE IF NOT EXISTS bars(
            code TEXT, date TEXT, open REAL, high REAL, low REAL,
            close REAL, volume REAL, amount REAL,
            PRIMARY KEY(code, date))""")
        c.execute("""CREATE TABLE IF NOT EXISTS meta(
            code TEXT PRIMARY KEY, name TEXT, updated_at TEXT, last_date TEXT, rows INTEGER)""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_bars_code ON bars(code)")
    finally:
        c.close()


def upsert_bars(code, name, bars):
    """只插入/覆盖传入的交易日，已有历史行不动；返回 (累计根数, 本次新增根数)。"""
    if not bars:
        return (0, 0)
    rows = [(code, b["date"], b["open"], b["high"], b["low"], b["close"], b["volume"], b["amount"])
            for b in bars]
    with _write_lock:
        c = _open()
        try:
            before = c.execute("SELECT COUNT(*) FROM bars WHERE code=?", (code,)).fetchone()[0]
            c.execute("BEGIN IMMEDIATE")
            c.executemany("INSERT OR REPLACE INTO bars VALUES(?,?,?,?,?,?,?,?)", rows)
            total = c.execute("SELECT COUNT(*) FROM bars WHERE code=?", (code,)).fetchone()[0]
            last = c.execute("SELECT MAX(date) FROM bars WHERE code=?", (code,)).fetchone()[0]
            c.execute("INSERT OR REPLACE INTO meta VALUES(?,?,?,?,?)",
                      (code, name, _now(), last, total))
            c.execute("COMMIT")
        except Exception:
            try:
                c.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            c.close()
    cache_clear(code)
    return (total, max(0, total - before))


def _query(sql, args=()):
    c = _open()
    try:
        return c.execute(sql, args).fetchall()
    finally:
        c.close()


def last_date(code):
    """该指数本地库中最后一根 K 线的日期（YYYY-MM-DD），无数据返回 None。"""
    m = get_meta(code)
    if m and m.get("last_date"):
        return m["last_date"]
    bars = get_bars(code)
    return bars[-1]["date"] if bars else None


def bar_count(code):
    m = get_meta(code)
    if m and m.get("rows"):
        return m["rows"]
    return len(get_bars(code))


def get_bars(code, limit=None):
    if limit:
        rows = _query("SELECT date,open,high,low,close,volume,amount FROM bars "
                      "WHERE code=? ORDER BY date DESC LIMIT ?", (code, limit))[::-1]
        return [{"date": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4],
                 "volume": r[5], "amount": r[6]} for r in rows]
    bars = _bars_cache.get(code)
    if bars is not None:
        return bars
    rows = _query("SELECT date,open,high,low,close,volume,amount FROM bars "
                  "WHERE code=? ORDER BY date ASC", (code,))
    bars = [{"date": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4],
             "volume": r[5], "amount": r[6]} for r in rows]
    with _cache_lock:
        _bars_cache[code] = bars
    return bars


def get_meta(code):
    if code in _meta_cache:
        return _meta_cache[code]
    rows = _query("SELECT code,name,updated_at,last_date,rows FROM meta WHERE code=?", (code,))
    m = None
    if rows:
        r = rows[0]
        m = {"code": r[0], "name": r[1], "updated_at": r[2], "last_date": r[3], "rows": r[4]}
    with _cache_lock:
        _meta_cache[code] = m
    return m


def all_meta():
    rows = _query("SELECT code,name,updated_at,last_date,rows FROM meta")
    out = [{"code": r[0], "name": r[1], "updated_at": r[2], "last_date": r[3], "rows": r[4]}
           for r in rows]
    with _cache_lock:
        for m in out:
            _meta_cache[m["code"]] = m
    return out


# ---------------- 预警配置 ----------------
_CONF_DEFAULT = {"rules": {}, "lines": {}}


def load_conf():
    try:
        with open(CONF_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"rules": {}, "lines": {}}


def save_conf(conf):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = CONF_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(conf, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONF_PATH)


def _now():
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
