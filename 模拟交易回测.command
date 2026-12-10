#!/usr/bin/env bash
# AlphaDesk 模拟交易回测（macOS 双击运行）
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
  python3 sim_trade.py
else
  echo "未找到 python3，请先安装 Python 3.9+"
  read -r -n 1 -p "按任意键退出…"
  exit 1
fi
if [ -f "reports/simulation_report.html" ]; then
  open "reports/simulation_report.html"
fi
read -r -n 1 -p "按任意键关闭窗口…"
