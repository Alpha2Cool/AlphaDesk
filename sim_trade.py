# -*- coding: utf-8 -*-
"""模拟交易命令行：按真实交易制度做无未来函数的逐日回测，输出 JSON / CSV / HTML 报告。

用法：
    python sim_trade.py                      # 默认跑近 7 年 + 近 4 年两个窗口
    python sim_trade.py --windows 7          # 只跑近 7 年
    python sim_trade.py --window 4 --capital 500000
    python sim_trade.py --out data/sim --report reports/simulation_report.html
"""
import argparse
import csv
import datetime
import html
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from app import registry, simtrade, store  # noqa: E402

MARKET_ORDER = ["A股", "港股", "美股"]
YEAR_WINDOWS = [(7, "近 7 年（倒数第 7 年起）"), (4, "近 4 年（第 7 年起）")]


def fmt(v, suffix="", digits=1):
    if v is None:
        return "—"
    if isinstance(v, str):
        return v
    return f"{v:,.{digits}f}{suffix}"


def color_for(v, cap=15.0):
    """涨红跌绿，按 cap 归一。"""
    if v is None:
        return "#141922", "#8b96a8"
    x = max(-1.0, min(1.0, v / cap))
    if x >= 0:
        r, g, b = 220, 60, 66
        alpha = 0.10 + 0.72 * x
        return f"rgba({r},{g},{b},{alpha:.3f})", "#ffe8e8"
    r, g, b = 40, 180, 130
    alpha = 0.10 + 0.72 * (-x)
    return f"rgba({r},{g},{b},{alpha:.3f})", "#e6fff6"


def _spark(series, bench, width=520, height=130):
    if not series:
        return ""
    vals = [x["equity"] for x in series]
    bvals = [x["equity"] for x in bench] if bench else []
    base = vals[0]
    allv = [v / base * 100 for v in vals] + ([v / bvals[0] * 100 for v in bvals] if bvals else [])
    lo, hi = min(allv), max(allv)
    if hi == lo:
        hi = lo + 1
    pad = (hi - lo) * 0.12
    lo, hi = lo - pad, hi + pad
    n = len(allv)

    def path(src, base_v):
        pts = []
        for i, v in enumerate(src):
            x = i / (len(src) - 1) * (width - 8) + 4 if len(src) > 1 else 4
            y = height - 6 - (v / base_v * 100 - lo) / (hi - lo) * (height - 12)
            pts.append(f"{x:.1f},{y:.1f}")
        return " ".join(pts)

    strat = path(vals, base)
    bp = path(bvals, bvals[0]) if bvals else ""
    grid = "".join(
        f'<line x1="4" y1="{6 + i * (height - 12) / 4:.1f}" x2="{width - 4}" '
        f'y2="{6 + i * (height - 12) / 4:.1f}" stroke="rgba(255,255,255,.05)"/>'
        for i in range(5))
    return (f'<svg viewBox="0 0 {width} {height}" class="spark" preserveAspectRatio="none">'
            f'{grid}<polyline points="{bp}" fill="none" stroke="#5d6b82" stroke-width="1.2" '
            f'stroke-dasharray="4 3"/><polyline points="{strat}" fill="none" stroke="#e6c07c" '
            f'stroke-width="1.6"/></svg>')


def _curve_block(items, key="equity"):
    rows = []
    for it in items:
        if it.get("error"):
            continue
        rows.append(
            f'<div class="curve"><div class="curve-head"><b>{html.escape(it["name"])}</b>'
            f'<span>{html.escape(it["market"])} · {it["stats"]["total"]:+.1f}% · '
            f'基准 {it["bench_stats"]["total"]:+.1f}%</span></div>'
            f'{_spark(it["equity"], it["benchmark"])}'
            f'<div class="curve-foot"><span>{it["start"]}</span><span>策略</span>'
            f'<span>基准</span><span>{it["end"]}</span></div></div>')
    return "".join(rows)


def _summary_table(items):
    head = ("<tr><th>市场</th><th>指数</th><th>策略收益</th><th>年化</th><th>最大回撤</th>"
            "<th>夏普</th><th>Calmar</th><th>交易</th><th>胜率</th><th>持仓占比</th>"
            "<th>基准收益</th><th>超额</th></tr>")
    rows = []
    for it in items:
        if it.get("error"):
            rows.append(f'<tr><td colspan="2">{html.escape(it["name"])}</td>'
                        f'<td colspan="10" class="err">{html.escape(it["error"])}</td></tr>')
            continue
        s, b = it["stats"], it["bench_stats"]
        ex = s["total"] - b["total"]
        cls = "up" if ex >= 0 else "down"
        rows.append(
            f'<tr><td>{html.escape(it["market"])}</td><td class="name">{html.escape(it["name"])}</td>'
            f'<td class="{"up" if s["total"] >= 0 else "down"}">{s["total"]:+.1f}%</td>'
            f'<td>{s["cagr"]:+.1f}%</td><td>{s["mdd"]:.1f}%</td><td>{fmt(s["sharpe"])}</td>'
            f'<td>{fmt(s["calmar"])}</td><td>{s["trades"]}</td><td>{s["win_rate"]:.0f}%</td>'
            f'<td>{s["exposure"]:.0f}%</td>'
            f'<td>{b["total"]:+.1f}%</td><td class="{cls}">{ex:+.1f}pp</td></tr>')
    return f'<table class="tbl"><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table>'


def _year_table(items):
    years = sorted({y["period"] for it in items if not it.get("error") for y in it["yearly"]})
    head = "<tr><th>年份</th>" + "".join(
        f"<th>{html.escape(it['name'])}</th>" for it in items if not it.get("error")) + "</tr>"
    rows = []
    for y in years:
        cells = []
        for it in items:
            if it.get("error"):
                continue
            v = next((x["ret"] for x in it["yearly"] if x["period"] == y), None)
            bg, fg = color_for(v)
            cells.append(f'<td style="background:{bg};color:{fg}">{fmt(v, "%")}</td>')
        rows.append(f"<tr><th>{y}</th>{''.join(cells)}</tr>")
    return f'<table class="tbl heat"><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table>'


def _monthly_blocks(items):
    blocks = []
    for it in items:
        if it.get("error"):
            continue
        by_year = {}
        for m in it["monthly"]:
            by_year.setdefault(m["period"][:4], {})[int(m["period"][5:7])] = m["ret"]
        rows = []
        for y in sorted(by_year):
            cells = "".join(
                f'<td style="background:{color_for(by_year[y].get(m))[0]};'
                f'color:{color_for(by_year[y].get(m))[1]}">{fmt(by_year[y].get(m), "%", 1)}</td>'
                for m in range(1, 13))
            year_ret = next((x["ret"] for x in it["yearly"] if x["period"] == y), None)
            rows.append(f'<tr><th>{y}</th>{cells}'
                        f'<td class="yr">{fmt(year_ret, "%")}</td></tr>')
        head = "".join(f"<th>{m}月</th>" for m in range(1, 13))
        blocks.append(
            f'<details class="mblock"{" open" if not blocks else ""}><summary><b>{html.escape(it["name"])}</b>'
            f'<span>{html.escape(it["market"])} · {it["stats"]["total"]:+.1f}%</span></summary>'
            f'<table class="tbl heat month"><thead><tr><th>年份</th>{head}<th>全年</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></details>')
    return "".join(blocks)


def _trade_table(items, limit=12):
    blocks = []
    for it in items:
        if it.get("error") or not it.get("trades"):
            continue
        rows = "".join(
            f'<tr><td>{t["entry"]}</td><td>{t["exit"]}</td><td>{t["days"]}</td>'
            f'<td>{t["entry_px"]:,.2f}</td><td>{t["exit_px"]:,.2f}</td>'
            f'<td class="{"up" if t["ret"] >= 0 else "down"}">{t["ret"]:+.2f}%</td>'
            f'<td>{html.escape(t["reason"])}</td></tr>'
            for t in it["trades"][-limit:][::-1])
        blocks.append(
            f'<details class="mblock"><summary><b>{html.escape(it["name"])}</b>'
            f'<span>{it["stats"]["trades"]} 笔 · 胜率 {it["stats"]["win_rate"]:.0f}%</span></summary>'
            f'<table class="tbl"><thead><tr><th>买入</th><th>卖出</th><th>持有(日)</th>'
            f'<th>买入价</th><th>卖出价</th><th>收益</th><th>平仓原因</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></details>')
    return "".join(blocks)


def rules_table():
    rows = []
    for mk in MARKET_ORDER:
        r = simtrade.MARKET_RULES[mk]
        rows.append(
            f'<tr><td>{mk}</td><td>{html.escape(r["vehicle"])}</td>'
            f'<td>{"T+1" if r["t_plus"] else "T+0 可回转"}</td>'
            f'<td>{html.escape(r["settle"])}</td>'
            f'<td>{html.escape(r["price_limit"])}</td>'
            f'<td>{r["commission"] * 100:.3f}%</td>'
            f'<td>{r["stamp_sell"] * 100:.4f}%</td>'
            f'<td>{r["slippage"] * 100:.2f}%</td>'
            f'<td>{html.escape(r["note"])}</td></tr>')
    return ('<table class="tbl"><thead><tr><th>市场</th><th>模拟标的</th><th>交易制度</th>'
            '<th>交收</th><th>涨跌停</th><th>佣金(双边)</th><th>印花/SEC</th><'
            'th>单边滑点</th><th>说明</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def build_report(results, path, capital, audits=None):
    windows = sorted(results.keys(), reverse=True)
    primary = results[windows[0]]
    tabs = "".join(
        f'<button class="tab{" on" if w == windows[0] else ""}" data-w="{w}">'
        f'{dict(YEAR_WINDOWS).get(w, f"近 {w} 年")}</button>' for w in windows)
    sections = []
    for w in windows:
        r = results[w]
        items = r["items"]
        ok = [x for x in items if not x.get("error")]
        avg = sum(x["stats"]["total"] for x in ok) / len(ok) if ok else 0
        bavg = sum(x["bench_stats"]["total"] for x in ok) / len(ok) if ok else 0
        avg_mdd = sum(x["stats"]["mdd"] for x in ok) / len(ok) if ok else 0
        sections.append(f"""
<section class="win" data-w="{w}" {'style="display:none"' if w != windows[0] else ''}>
  <div class="stats">
    <div><span>交易窗口</span><b>{ok[0]['start']} → {ok[0]['end']}</b></div>
    <div><span>{len(ok)} 个指数平均收益</span><b class="{'up' if avg>=0 else 'down'}">{avg:+.1f}%</b></div>
    <div><span>平均最大回撤</span><b>{avg_mdd:.1f}%</b></div>
    <div><span>等权基准</span><b>{bavg:+.1f}%</b></div>
  </div>
  {_summary_table(items)}
  <h3>权益曲线（起点 = 100，金色策略 / 灰色虚线买入持有）</h3>
  <div class="curves">{_curve_block(items)}</div>
  <h3>逐年收益</h3>
  {_year_table(items)}
  <h3>逐月收益（涨红跌绿，最后一列为该年合计）</h3>
  {_monthly_blocks(items)}
  <h3>最近成交（每指数最近 12 笔）</h3>
  {_trade_table(items)}
</section>""")

    if audits:
        ok = all(a["ok"] for a in audits)
        badge = (f'<div class="badge {"ok" if ok else "bad"}">'
                 f'{"✔" if ok else "✖"} 因果性自检：{len(audits)} 个市场样本、'
                 f'{sum(a["checked_days"] for a in audits)} 个历史截断点，'
                 f'指标与评分 {"0 处差异" if ok else "存在差异，请检查"}</div>')
    else:
        badge = ""
    doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AlphaDesk · 模拟交易回测报告</title>
<style>
:root{{--bg:#05070b;--card:#0d131b;--line:rgba(255,255,255,.07);--tx:#dbe3ee;--mut:#8b96a8;--gold:#e6c07c}}
*{{box-sizing:border-box}}
body{{margin:0;background:radial-gradient(1200px 600px at 50% -10%,#101826,#05070b 60%);color:var(--tx);
font:14px/1.6 "Microsoft YaHei",-apple-system,Segoe UI,sans-serif;padding:28px 32px 60px}}
h1{{font-size:22px;margin:0 0 4px;letter-spacing:.5px}}
h2{{font-size:17px;margin:26px 0 10px;color:#fff}}
h3{{font-size:14px;margin:22px 0 8px;color:var(--gold);font-weight:600}}
.sub{{color:var(--mut);font-size:12px}}
.tabs{{display:flex;gap:8px;margin:16px 0}}
.tab{{background:#111923;border:1px solid var(--line);color:#9fb0c6;border-radius:8px;
padding:6px 14px;font-size:12px;cursor:pointer}}
.tab.on{{border-color:rgba(230,192,124,.6);color:var(--gold);background:rgba(230,192,124,.08)}}
.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:12px 0 16px}}
.stats div{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px}}
.stats span{{display:block;color:var(--mut);font-size:11px;margin-bottom:4px}}
.stats b{{font-size:18px;font-variant-numeric:tabular-nums}}
.tbl{{width:100%;border-collapse:collapse;font-size:12px;background:var(--card);
border:1px solid var(--line);border-radius:10px;overflow:hidden}}
.tbl th,.tbl td{{padding:7px 9px;border-bottom:1px solid var(--line);text-align:right;
font-variant-numeric:tabular-nums;white-space:nowrap}}
.tbl th{{color:#9fb0c6;font-weight:500;background:#0a1017;text-align:right}}
.tbl td.name,.tbl th:first-child,.tbl td:first-child{{text-align:left}}
.tbl tbody tr:hover{{background:rgba(255,255,255,.03)}}
.heat td{{font-size:11px;text-align:center}}
.month td{{min-width:44px}}
.yr{{font-weight:600}}
.up{{color:#ff7b82}} .down{{color:#34d399}}
.curves{{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}}
.curve{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px}}
.curve-head{{display:flex;justify-content:space-between;font-size:12px;margin-bottom:2px}}
.curve-head span{{color:var(--mut)}}
.spark{{width:100%;height:120px;display:block}}
.curve-foot{{display:flex;justify-content:space-between;color:#5d6b82;font-size:10px}}
details.mblock{{background:var(--card);border:1px solid var(--line);border-radius:10px;
margin:8px 0;padding:10px 12px}}
details.mblock summary{{cursor:pointer;display:flex;justify-content:space-between;
font-size:12px;color:#cfd8e5}}
details.mblock summary span{{color:var(--mut)}}
details[open] summary{{margin-bottom:8px}}
.note{{background:#0d131b;border-left:3px solid var(--gold);padding:12px 16px;border-radius:8px;
color:#b9c4d3;font-size:12px;line-height:1.8}}
.badge{{display:inline-block;margin-top:10px;padding:5px 12px;border-radius:999px;font-size:11px;
border:1px solid rgba(52,211,153,.4);color:#34d399;background:rgba(52,211,153,.08)}}
.badge.bad{{border-color:#ff7b82;color:#ff7b82;background:rgba(255,123,130,.08)}}
</style></head><body>
<h1>AlphaDesk · 模拟交易回测</h1>
<div class="sub">按真实交易制度逐日撮合 · 第 i 日收盘出信号、第 i+1 日开盘成交 · 初始资金
{capital:,.0f} · 生成于 {store._now()}</div>
{badge}
<div class="tabs">{tabs}</div>
{sections[0] if len(sections)==1 else ''.join(sections)}

<h2>交易制度与费用假设</h2>
{rules_table()}
<div class="note">
<b>无未来函数</b>：所有信号只用当日及以前的收盘数据，成交在下一交易日开盘；指标窗口（MA250、250 日分位、
ATR 等）都向前看，从不使用未来数据。暖机期用 2016 年以来的历史，交易窗口之外的数据只用于计算指标，不参与撮合。<br>
<b>T+1 的落地方式</b>：A 股当日买入的持仓在当天的止损信号会被拒绝，顺延到次一交易日开盘执行；港股 / 美股为 T+0，
当日买入当日触发止损即可平仓。信号卖出同样在次日开盘成交，因此 A 股实际最短持有一夜 + 一个交易日。<br>
<b>计价的近似</b>：以指数点位当净值、按金额全额买卖，忽略最小交易单位、最低佣金、融券与分红；跨境指数不做汇率对冲。
</div>

<h2>策略规则</h2>
<div class="note">
入场：综合评分 ≥ 58（趋势 24% / 动量 22% / 位置 14% / 波动 9% / 量能 6% 归一到 0–100）且收盘价站上 MA120。<br>
出场：评分 ≤ 50 或收盘跌破 MA60×0.97；另有跟踪止损：持仓期最高收盘价回撤 8×ATR14 触发（次日开盘或盘中触发价成交）。<br>
止损后冷静 2 个交易日再考虑入场；空仓期间现金收益按 0 计（保守）。<br>
每个指数独立运行、满仓单标的，不做组合优化与仓位管理——目的是检验“规则 + 指标”本身，而不是做一个多资产配置模型。
</div>
<script>
document.querySelectorAll('.tab').forEach(t=>t.onclick=()=>{{
  document.querySelectorAll('.tab').forEach(x=>x.classList.remove('on'));
  t.classList.add('on');
  document.querySelectorAll('.win').forEach(s=>s.style.display=(s.dataset.w===t.dataset.w?'':'none'));
}});
</script>
</body></html>"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
    return path


def write_csv(results, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "summary.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["窗口(年)", "市场", "指数", "策略收益%", "年化%", "波动%", "夏普", "最大回撤%",
                    "Calmar", "交易笔数", "胜率%", "平均盈利%", "平均亏损%", "盈亏比",
                    "持仓占比%", "基准收益%", "超额pp", "起始", "结束"])
        for win, r in results.items():
            for it in r["items"]:
                if it.get("error"):
                    continue
                s, b = it["stats"], it["bench_stats"]
                w.writerow([win, it["market"], it["name"], s["total"], s["cagr"], s["vol"],
                            s["sharpe"], s["mdd"], s["calmar"], s["trades"], s["win_rate"],
                            s["avg_win"], s["avg_loss"], s["profit_factor"], s["exposure"],
                            b["total"], round(s["total"] - b["total"], 2), it["start"], it["end"]])
    with open(os.path.join(out_dir, "yearly.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["窗口(年)", "市场", "指数", "年份", "策略收益%", "基准收益%"])
        for win, r in results.items():
            for it in r["items"]:
                if it.get("error"):
                    continue
                by = {x["period"]: x["ret"] for x in it.get("bench_yearly", [])}
                for y in it["yearly"]:
                    w.writerow([win, it["market"], it["name"], y["period"], y["ret"], by.get(y["period"])])
    with open(os.path.join(out_dir, "monthly.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["窗口(年)", "市场", "指数", "月份", "策略收益%", "基准收益%"])
        for win, r in results.items():
            for it in r["items"]:
                if it.get("error"):
                    continue
                by = {x["period"]: x["ret"] for x in it.get("bench_monthly", [])}
                for m in it["monthly"]:
                    w.writerow([win, it["market"], it["name"], m["period"], m["ret"], by.get(m["period"])])
    with open(os.path.join(out_dir, "trades.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["窗口(年)", "市场", "指数", "买入日", "卖出日", "持有交易日", "买入价",
                    "卖出价", "收益%", "原因"])
        for win, r in results.items():
            for it in r["items"]:
                if it.get("error"):
                    continue
                for t in it["trades"]:
                    w.writerow([win, it["market"], it["name"], t["entry"], t["exit"], t["days"],
                                t["entry_px"], t["exit_px"], t["ret"], t["reason"]])
    return out_dir


def main():
    ap = argparse.ArgumentParser(description="AlphaDesk 模拟交易回测")
    ap.add_argument("--windows", default="7,4", help="交易窗口年数，逗号分隔（默认 7,4）")
    ap.add_argument("--capital", type=float, default=simtrade.DEFAULTS["capital"])
    ap.add_argument("--entry", type=float, default=58, help="入场评分阈值")
    ap.add_argument("--exit", type=float, default=50, help="出场评分阈值")
    ap.add_argument("--stop-atr", type=float, default=8.0, help="跟踪止损 ATR 倍数")
    ap.add_argument("--cooldown", type=int, default=2)
    ap.add_argument("--out", default=os.path.join(BASE, "data", "sim"))
    ap.add_argument("--report", default=os.path.join(BASE, "reports", "simulation_report.html"))
    ap.add_argument("--json-only", action="store_true")
    args = ap.parse_args()

    params = dict(entry_score=args.entry, exit_score=args.exit,
                  stop_atr=args.stop_atr, cooldown=args.cooldown, capital=args.capital)
    windows = [int(x) for x in args.windows.split(",") if x.strip()]
    results = {}
    for win in windows:
        print(f"模拟近 {win} 年…")
        results[win] = simtrade.run_window(win, params)
        ok = [x for x in results[win]["items"] if not x.get("error")]
        print(f"  {len(ok)} 个指数，平均收益 "
              f"{sum(x['stats']['total'] for x in ok) / max(len(ok), 1):+.1f}%")

    os.makedirs(args.out, exist_ok=True)
    audits = []
    for code in ("000001", "HSI", "SPX"):
        a = simtrade.audit_no_lookahead(code)
        audits.append(a)
        print(f"  因果自检 {code}: {a['checked_days']} 个截断点 · "
              f"{'通过' if a['ok'] else '发现差异 ' + str(a['diffs'][:2])}")
    for win, r in results.items():
        r["audit"] = audits
        simtrade.save_json(r, os.path.join(args.out, f"sim_{win}y.json"))
    write_csv(results, args.out)
    if not args.json_only:
        build_report(results, args.report, args.capital, audits)
        print("报告：", args.report)
    print("数据：", args.out)


if __name__ == "__main__":
    main()
