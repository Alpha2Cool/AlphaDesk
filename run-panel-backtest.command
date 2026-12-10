#!/bin/bash
# AlphaDesk · macOS 面板回测启动器（在 Finder 里双击即可）
# 逻辑：切到脚本所在目录 → 找一个 >=3.9 的 python3 → 跑 panel_report.py → 失败时留住窗口看日志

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
AlphaDesk 回测需要 Python 3.9 或更新的版本，但这台机器上没找到。

安装方式（二选一）：
  1) 官网安装包：https://www.python.org/downloads/macos/
  2) 已装 Homebrew：在终端执行  brew install python
EOF
  pause
  exit 1
fi

echo "AlphaDesk · 面板策略回测"
echo "Python: $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])'))"
echo
echo "正在回测十个指数，大概 10–30 秒；跑完会自动用浏览器打开 reports/panel_report.html。"
echo

"$PY" panel_report.py
code=$?

if [ "$code" -ne 0 ]; then
  echo
  echo "回测失败（退出码 $code）。常见原因：data/market.db 不存在或行情未同步。"
  pause
  exit "$code"
fi

echo
echo "完成：reports/panel_report.html"
