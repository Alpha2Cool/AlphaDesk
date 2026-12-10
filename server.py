# -*- coding: utf-8 -*-
"""本地 HTTP 服务：静态页面 + JSON API。"""
import json
import mimetypes
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app import analysis, autoupdate, breadth, crossasset, feed, macro, registry, store

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
REPORT_FILE = os.path.join(BASE_DIR, "reports", "simulation_report.html")
_overview_cache = {"ts": 0, "data": None}
_ov_lock = threading.Lock()
refresh_state = {"running": False, "done": 0, "total": 0, "result": None,
                 "added": 0, "msg": ""}
_started_at = time.time()


def _json(handler, obj, code=200):
    body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def overview(force=False):
    if not force and _overview_cache["data"] and time.time() - _overview_cache["ts"] < 120:
        return _overview_cache["data"]
    # 同一时刻只允许一个线程做整表计算，其余请求直接返回上一版缓存，避免重复计算拖垮接口
    if not _ov_lock.acquire(blocking=False):
        return _overview_cache["data"] or {"items": [], "updated": store._now(), "uptime": 1}
    try:
        items = []
        for it in registry.INDICES:
            try:
                d = analysis.compute_cached(it["code"])
                s = d["snapshot"]
                score, _ = analysis._score(s, crossasset.regime_score(it["code"]),
                                           breadth.score(it["market"]))
                label, _n = analysis._verdict(score)
                spark = d["close"][-90:]
                step = max(1, len(spark) // 60)
                items.append({
                    "code": it["code"], "name": it["name"], "market": it["market"],
                    "last": round(s["close"], 2), "pct": round(s["pct"], 2),
                    "date": s["date"], "score": score, "verdict": label,
                    "spark": [round(x, 2) for x in spark[::step]],
                    "ma_state": s["ma_state"],
                    "market_cap": None,
                })
            except Exception as e:
                items.append({"code": it["code"], "name": it["name"], "market": it["market"],
                              "error": str(e)})
        data = {"items": items, "updated": store._now(),
                "uptime": int(time.time() - _started_at)}
        _overview_cache["data"], _overview_cache["ts"] = data, time.time()
        return data
    finally:
        _ov_lock.release()


def do_refresh(codes=None, note="手动刷新", full=False):
    """增量抓取并返回本次新增根数（自动调度与手动刷新共用）。"""
    if refresh_state["running"]:
        return 0
    targets = codes or [i["code"] for i in registry.INDICES]
    refresh_state.update(running=True, done=0, total=len(targets), result=None,
                         added=0, msg=note)
    res = feed.refresh(codes, progress=lambda c, r: refresh_state.update(done=refresh_state["done"] + 1),
                       full=full)
    try:
        macro.refresh_macro()
    except Exception:
        pass
    try:
        breadth.invalidate()
        breadth.snapshot_a(force=True)
    except Exception:
        pass
    added = sum(v.get("new", 0) for v in res.values() if isinstance(v, dict))
    ok = sum(1 for v in res.values() if isinstance(v, dict) and "error" not in v)
    refresh_state.update(running=False, result=f"{ok}/{len(targets)}", added=added, msg=note)
    analysis.invalidate()
    crossasset.invalidate()
    overview(force=True)
    return added


class Handler(BaseHTTPRequestHandler):
    server_version = "AlphaDesk/1.0"

    def log_message(self, fmt, *args):
        pass

    # ---------- 静态资源 ----------
    def _static(self, path):
        if path == "/" or path == "":
            path = "/index.html"
        fs = os.path.normpath(os.path.join(WEB_DIR, path.lstrip("/")))
        if not fs.startswith(WEB_DIR) or not os.path.isfile(fs):
            self.send_error(404)
            return
        ctype = mimetypes.guess_type(fs)[0] or "application/octet-stream"
        with open(fs, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") or ctype.endswith("javascript") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        p = u.path
        try:
            if p == "/api/overview":
                return _json(self, overview(q.get("force", ["0"])[0] == "1"))
            if p == "/api/series":
                code = q.get("code", ["000001"])[0]
                span = q.get("span", ["10y"])[0]
                return _json(self, analysis.series(code, span))
            if p == "/api/analysis":
                code = q.get("code", ["000001"])[0]
                h = int(q.get("horizon", ["20"])[0])
                return _json(self, analysis.analysis(code, h))
            if p == "/api/macro":
                code = q.get("code", ["000001"])[0]
                days = int(q.get("days", ["760"])[0])
                cx = crossasset.panel(code, days)
                if not cx:
                    return _json(self, {"items": [], "regime": None, "chart": {"dates": [], "series": []}})
                return _json(self, {"code": code, "items": cx["items"], "regime": cx["regime"],
                                    "chart": cx["chart"]})
            if p == "/api/breadth":
                code = q.get("code", ["000001"])[0]
                days = int(q.get("days", ["1300"])[0])
                b = breadth.payload(code, days)
                if not b:
                    return _json(self, {"error": "no breadth"})
                return _json(self, b)
            if p == "/api/config":
                code = q.get("code", ["000001"])[0]
                conf = store.load_conf()
                return _json(self, {"code": code,
                                    "rules": conf.get("rules", {}).get(code, {}),
                                    "lines": (conf.get("lines") or {}).get(code, [])})
            if p == "/api/refresh/status":
                return _json(self, refresh_state)
            if p == "/api/autoupdate":
                return _json(self, autoupdate.status())
            if p == "/api/health":
                return _json(self, {"ok": True, "uptime": int(time.time() - _started_at),
                                    "auto": autoupdate.STATE["enabled"]})
            if p == "/report":
                if not os.path.isfile(REPORT_FILE):
                    return _json(self, {"error": "尚未生成回测报告，先运行 python sim_trade.py"}, 404)
                with open(REPORT_FILE, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(data)
                return
            if p.startswith("/api/"):
                return _json(self, {"error": "unknown endpoint"}, 404)
            return self._static(p)
        except Exception as e:
            return _json(self, {"error": str(e)}, 500)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
        except Exception:
            body = {}
        try:
            if u.path == "/api/refresh":
                codes = body.get("codes")
                full = bool(body.get("full"))
                if refresh_state["running"] or autoupdate.STATE["running"]:
                    return _json(self, {"ok": False, "msg": "刷新进行中"})
                threading.Thread(target=do_refresh, kwargs={"codes": codes, "full": full},
                                 daemon=True).start()
                return _json(self, {"ok": True, "msg": "已开始刷新"})
            if u.path == "/api/autoupdate":
                if "enabled" in body:
                    autoupdate.STATE["enabled"] = bool(body["enabled"])
                if body.get("interval_min"):
                    autoupdate.POLL_SECONDS = max(60, int(float(body["interval_min"])) * 60)
                    autoupdate.STATE["interval"] = autoupdate.POLL_SECONDS // 60
                return _json(self, {"ok": True, **autoupdate.status()})
            if u.path == "/api/alerts/rule":
                code, rid = body.get("code"), body.get("id")
                if not code or not rid:
                    return _json(self, {"error": "缺少参数"}, 400)
                conf = store.load_conf()
                rc = conf.setdefault("rules", {}).setdefault(code, {})
                item = rc.setdefault(rid, {})
                if "enabled" in body:
                    item["enabled"] = bool(body["enabled"])
                if "threshold" in body and body["threshold"] is not None:
                    item["threshold"] = float(body["threshold"])
                store.save_conf(conf)
                analysis.invalidate()
                return _json(self, {"ok": True, "rules": rc})
            if u.path == "/api/alerts/line":
                code = body.get("code")
                conf = store.load_conf()
                lines = conf.setdefault("lines", {}).setdefault(code, [])
                if body.get("action") == "delete":
                    conf["lines"][code] = [x for x in lines if x.get("id") != body.get("id")]
                else:
                    price = body.get("price")
                    price = float(str(price).replace(",", ""))
                    if price <= 0:
                        return _json(self, {"error": "价格需大于 0"}, 400)
                    lines.append({"id": "l%d" % int(time.time() * 1000),
                                  "price": price, "label": (body.get("label") or "关键价位")[:12],
                                  "kind": body.get("kind", "custom")})
                    conf["lines"][code] = lines[-8:]
                store.save_conf(conf)
                analysis.invalidate()
                return _json(self, {"ok": True, "lines": conf["lines"].get(code, [])})
            return _json(self, {"error": "unknown endpoint"}, 404)
        except Exception as e:
            return _json(self, {"error": str(e)}, 500)


def start(port=8765):
    store.init_db()
    for p in range(port, port + 12):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    else:
        raise RuntimeError("没有可用端口")
    httpd.request_queue_size = 64        # 首页会一次并发 8~10 个接口，避免队列被打满
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    autoupdate.start(do_refresh)
    return httpd.server_address[1]
