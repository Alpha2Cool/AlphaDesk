# -*- coding: utf-8 -*-
"""AlphaDesk 启动入口：本地服务 + 原生桌面窗口（pywebview / Edge 回退）。"""
import os
import subprocess
import sys
import threading
import time
import traceback
import webbrowser

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from app import feed, macro, store  # noqa: E402
import server  # noqa: E402

LOG = os.path.join(BASE, "data", "app.log")


def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except Exception:
        pass


def warm():
    try:
        server.overview(force=True)
    except Exception:
        pass

# Chromium 系浏览器（macOS）的 app 模式：没有地址栏，观感接近原生客户端
MAC_APPS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)


def app_window(url):
    """开一个无边框的应用窗口：Windows 走 Edge，macOS 走 Chrome/Edge。"""
    w, h, sw, sh = screen_box()
    if sys.platform == "darwin":
        for exe in MAC_APPS:
            if os.path.isfile(exe):
                subprocess.Popen([exe, f"--app={url}", f"--window-size={w},{h}",
                                  f"--window-position={max(0, (sw - w) // 2)},"
                                  f"{max(0, (sh - h) // 2 - 20)}",
                                  "--no-first-run", "--no-default-browser-check"])
                return True
        return False

    candidates = [
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                     r"Microsoft\Edge\Application\msedge.exe"),
    ]
    for exe in candidates:
        if os.path.isfile(exe):
            subprocess.Popen([exe, f"--app={url}", f"--window-size={w},{h}",
                              f"--window-position={(sw - w) // 2},{max(0, (sh - h) // 2 - 20)}",
                              "--disable-features=msEdgeSidebarV2",
                              "--no-first-run", "--no-default-browser-check"])
            return True
    return False


def boot_macro():
    try:
        macro.ensure_macro()
        from app import analysis, breadth, crossasset
        try:
            breadth.snapshot_a()
        except Exception:
            log(traceback.format_exc())
        breadth.invalidate()
        analysis.invalidate()
        crossasset.invalidate()
        server.overview(force=True)
    except Exception:
        log(traceback.format_exc())


def _breadth_catchup():
    """启动时补全市场宽度的最新一天（沪深 / 港股），后台跑，不挡界面。"""
    from app import fullbreadth
    s = fullbreadth.stats()
    for mk, idx in (("A", "000001"), ("HK", "HSI")):
        last_full = (s.get(mk) or {}).get("到")
        last_idx = store.last_date(idx)
        if last_idx and (not last_full or last_full < last_idx):
            threading.Thread(target=fullbreadth.daily, args=(mk,), daemon=True,
                             name=f"breadth-boot-{mk}").start()


def boot_background():
    """单线程序列化启动：先用本地库把界面渲染出来，再去抓网上的新数据。

    并发预热（多次 overview + 跨资产抓取同时跑）会把 GIL 拖满、把接口拖慢，
    所以启动阶段只留这一条后台链路。
    """
    try:
        from app import fullbreadth
        fullbreadth.init()
    except Exception:
        log(traceback.format_exc())
    try:
        feed.ensure_data()
    except Exception:
        log(traceback.format_exc())
    warm()
    boot_macro()
    try:
        _breadth_catchup()
    except Exception:
        log(traceback.format_exc())


def screen_box():
    if sys.platform == "darwin":
        try:
            # Finder 的桌面窗口边界基本等于主屏分辨率（含菜单栏），比硬编码靠谱
            out = subprocess.check_output(
                ["osascript", "-e", 'tell application "Finder" to get bounds of window of desktop'],
                timeout=8).decode("utf-8", "ignore")
            nums = [int(float(x)) for x in out.strip().split(",")]
            sw, sh = nums[2], nums[3]
            if sw > 800 and sh > 600:
                return int(sw * 0.93), int(sh * 0.92), sw, sh
        except Exception:
            pass
        return 1500, 950, 1680, 1050
    try:
        import ctypes
        sw = ctypes.windll.user32.GetSystemMetrics(0)
        sh = ctypes.windll.user32.GetSystemMetrics(1)
        return int(sw * 0.92), int(sh * 0.92), sw, sh
    except Exception:
        return 1600, 960, 1920, 1080


def start_embedded_window(url):
    """pywebview 原生窗口（可选）。Windows 上 WebView2 的 COM 消息循环偶尔会长时间
    占住 GIL，导致本地接口被拖死，因此默认不再使用，仅在设置环境变量
    ALPHADESK_WEBVIEW=1 时启用。"""
    try:
        import webview

        class Api:
            def __init__(self):
                self.window = None
                self._max = False

            def minimize(self):
                self.window.minimize()

            def maximize(self):
                if self._max:
                    self.window.restore()
                else:
                    self.window.maximize()
                self._max = not self._max

            def close(self):
                self.window.destroy()

        api = Api()
        w, h, sw, sh = screen_box()
        x, y = (sw - w) // 2, max(0, (sh - h) // 2 - 10)
        window = webview.create_window(
            "AlphaDesk · 多市场指数研判终端", url,
            width=w, height=h, x=x, y=y, min_size=(1280, 760),
            background_color="#05070b", js_api=api,
        )
        api.window = window
        webview.start(debug=False)
        return True
    except Exception as e:
        log("pywebview failed: " + repr(e))
        log(traceback.format_exc())
        return False


def main():
    store.init_db()
    threading.Thread(target=boot_background, daemon=True).start()
    port = server.start(8765)
    url = f"http://127.0.0.1:{port}/"
    log(f"server on {url}")

    if os.environ.get("ALPHADESK_WEBVIEW") == "1":
        if start_embedded_window(url):
            return

    if app_window(url):
        # 无边框应用窗口（Windows Edge / macOS Chrome）：没有地址栏，观感接近原生客户端，
        # 也不会像 WebView2 那样把 Python 线程拖住。
        while True:
            time.sleep(3600)
    log("no chromium app window, fallback to default browser")
    webbrowser.open(url)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log(traceback.format_exc())
        raise
