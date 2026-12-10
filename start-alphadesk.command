#!/bin/bash
# AlphaDesk · macOS 启动器（在 Finder 里双击即可）
# 逻辑：切到脚本所在目录 → 找一个 ≥3.9 的 python3 → 跑 main.py → 出错时留住窗口看日志

cd "$(dirname "$0")" || exit 1

export PYTHONIOENCODING=utf-8
export PYTHONUNBUFFERED=1

pause() {
  echo
  read -r -n 1 -s -p "按任意键关闭这个窗口…"
  echo
}

PY=""
for cand in "$(command -v python3 2>/dev/null)" \
            /opt/homebrew/bin/python3 \
            /usr/local/bin/python3 \
            /usr/bin/python3; do
  [ -n "$cand" ] && [ -x "$cand" ] || continue
  if "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
    PY="$cand"
    break
  fi
done

if [ -z "$PY" ]; then
  cat <<'EOF'
AlphaDesk 需要 Python 3.9 或更新的版本，但这台机器上没找到。

安装方式（二选一）：
  1) 官网安装包：https://www.python.org/downloads/macos/
     装完再双击本文件即可。
  2) 已装 Homebrew：在终端执行  brew install python

提示：装好后如果仍提示找不到，可以在终端执行  /usr/bin/python3 --version
      确认系统自带 Python 是否可用（macOS 12 及以上一般自带 3.9+）。
EOF
  pause
  exit 1
fi

echo "AlphaDesk · 多市场指数研判终端"
echo "Python: $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])'))"
echo
echo "首次运行会把近 10 年行情补进本地库，可能等 1–2 分钟；之后打开只做增量更新。"
echo "浏览器窗口会自动弹出；关闭本窗口或按 Ctrl+C 即停止服务。"
echo

"$PY" main.py
code=$?

if [ "$code" -ne 0 ]; then
  echo
  echo "启动失败（退出码 $code）。日志在 data/app.log，可以把最后几行发给我。"
  if [ -f data/app.log ]; then
    echo "—— 最近的日志 ——"
    tail -n 12 data/app.log
  fi
  pause
fi
