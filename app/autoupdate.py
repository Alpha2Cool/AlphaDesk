# -*- coding: utf-8 -*-
"""自动增量更新调度：盘中轮询、收盘补抓、空闲兜底。

规则：
- 盘中（各市场交易时段）每 5 分钟增量抓取一次，拿到当日正在形成的 K 线；
- 收盘瞬间补抓一次，锁定收盘价；
- 连续 3 小时没有任何动作（午休、周末、深夜）时做一次全市场兜底同步；
- 启动时先做一次全市场增量同步，保证"打开就是最新"。
只追加新交易日，历史行不动。
"""
import datetime
import threading
import time

from . import registry

# 各市场盘中时段（本地时间 HH:MM，含集合竞价后与尾盘）
WINDOWS = {
    "A股": [("09:20", "11:35"), ("12:55", "15:12")],
    "港股": [("09:20", "12:05"), ("12:55", "16:22")],
    "美股": [("21:20", "23:59"), ("00:00", "05:12")],
}
MARKET_CODES = {}
for _it in registry.INDICES:
    MARKET_CODES.setdefault(_it["market"], []).append(_it["code"])

POLL_SECONDS = 300        # 盘中轮询间隔
IDLE_SECONDS = 3 * 3600   # 空闲兜底间隔

STATE = {
    "enabled": True,
    "interval": POLL_SECONDS // 60,
    "running": False,
    "last_run": None,
    "last_note": "等待首次同步",
    "last_added": 0,
    "started": None,
    "session": {},
}
_lock = threading.Lock()
_runner = None            # server.do_refresh 注入
_stop = threading.Event()
_last_activity = [time.time()]
_prev_kind = {}
_close_done = {}


def set_runner(fn):
    global _runner
    _runner = fn


def _session(market, now):
    """当前是否处于该市场盘中；返回 'intraday' 或 None。"""
    t = now.strftime("%H:%M")
    wk = now.weekday()
    for a, b in WINDOWS.get(market, []):
        if a <= b:
            if wk < 5 and a <= t <= b:
                return "intraday"
        else:  # 跨零点（美股）
            if t >= a and wk < 5:
                return "intraday"
            if t <= b and ((wk - 1) % 7) < 5:
                return "intraday"
    return None


def _run(codes, note):
    """调用注入的刷新函数；正在手动刷新时跳过。"""
    if not _runner or STATE["running"]:
        return
    STATE["running"] = True
    added, err = 0, None
    try:
        added = _runner(codes, note) or 0
    except Exception as e:  # 单次失败不影响调度
        err = str(e)[:60]
    finally:
        STATE["running"] = False
        STATE["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
        STATE["last_added"] = added
        if err:
            STATE["last_note"] = f"{note}失败：{err}"
        elif added:
            STATE["last_note"] = f"{note} · 新增 {added} 根"
        else:
            STATE["last_note"] = f"{note} · 已是最新"
        _last_activity[0] = time.time()


def _breadth_daily(market):
    """收盘后重算当日全市场宽度（沪深 / 港股逐股聚合），再让缓存失效。"""
    try:
        from . import fullbreadth, breadth as bw, analysis
        code = {"A股": "A", "港股": "HK"}.get(market)
        if not code:
            return
        fullbreadth.daily(code, log=lambda *_: None)
        bw.invalidate()
        analysis.invalidate()
    except Exception:
        pass


def _loop():
    _last_activity[0] = time.time()
    last_poll = {}
    while not _stop.is_set():
        try:
            if STATE["enabled"]:
                now = datetime.datetime.now()
                kinds = {m: _session(m, now) for m in MARKET_CODES}
                STATE["session"] = {m: (k == "intraday") for m, k in kinds.items()}

                # 1) 盘中轮询
                for m, kind in kinds.items():
                    if not kind:
                        continue
                    if time.time() - last_poll.get(m, 0) >= POLL_SECONDS:
                        last_poll[m] = time.time()
                        _run(MARKET_CODES[m], f"{m}盘中")

                # 2) 收盘补抓：从盘中切到非盘中时抓一次，同日只抓一次
                today = now.strftime("%Y-%m-%d")
                for m, kind in kinds.items():
                    if _prev_kind.get(m) == "intraday" and not kind and _close_done.get(m) != today:
                        _close_done[m] = today
                        last_poll[m] = time.time()
                        _run(MARKET_CODES[m], f"{m}收盘")
                        threading.Thread(target=_breadth_daily, args=(m,), daemon=True,
                                         name=f"breadth-{m}").start()

                # 3) 空闲兜底
                if time.time() - _last_activity[0] >= IDLE_SECONDS and not any(kinds.values()):
                    _run(None, "兜底同步")

                _prev_kind.update(kinds)
        except Exception:
            pass
        _stop.wait(30)


def start(runner=None):
    if runner:
        set_runner(runner)
    STATE["started"] = time.strftime("%Y-%m-%d %H:%M:%S")
    # 先做一次全市场启动同步，再进入调度循环
    threading.Thread(target=lambda: _run(None, "启动同步"), daemon=True, name="autosync-boot").start()
    threading.Thread(target=_loop, daemon=True, name="autoupdate").start()
    return STATE


def status():
    s = dict(STATE)
    s["next_in"] = None
    if s["enabled"] and any(s.get("session", {}).values()):
        s["next_in"] = max(0, POLL_SECONDS - int(time.time() - _last_activity[0]) % POLL_SECONDS)
    return s
