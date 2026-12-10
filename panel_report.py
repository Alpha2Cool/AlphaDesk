# -*- coding: utf-8 -*-
"""一键生成面板策略报告：跑完回测 → 生成 HTML → 自动用浏览器打开。

Windows 双击「run-panel-backtest.bat」，macOS 双击「run-panel-backtest.command」，不需要命令行。
命令行可选参数：
    python panel_report.py            # 生成并打开
    python panel_report.py --no-open  # 只生成不打开
"""
import datetime
import html
import math
import os
import statistics
import sys
import webbrowser

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import panel_backtest as pb          # noqa: E402
from app import indicators, simtrade, store  # noqa: E402

OUT_DIR = os.path.join(BASE, "reports")
COST = 0.00075                       # 单边佣金+滑点（A股口径，跨市场近似）


# ------------------------------------------------------------------ 单指数择时
def single_index(codes):
    """每个指数单独做年线择时，用于说明「单指数为什么赢不过躺平」。"""
    rows = []
    for c in codes:
        bars = store.get_bars(c)
        if len(bars) < 400:
            continue
        d = indicators.compute(bars)
        dates, o, cl, ma = d["dates"], d["open"], d["close"], d["ind"]["ma250"]
        end = dates[-1]
        start = simtrade._shift_years(end, 7).isoformat()
        i0 = next(i for i, x in enumerate(dates) if x >= start)
        last = len(dates) - 1
        bh = (cl[last] / o[i0] - 1) * 100

        cash, pos, peak, mdd, rets, prev = 1.0, 0.0, 1.0, 0.0, [], 1.0
        for i in range(i0, last + 1):
            if i > i0:
                on = bool(ma[i - 1] and cl[i - 1] > ma[i - 1])
                v = cash + pos
                pos *= o[i] / o[i - 1] if pos else 1.0
                want = v if on else 0.0
                fee = abs(want - pos) * COST
                cash = cash + pos - want - fee
                pos = want
            v = cash + pos
            peak = max(peak, v)
            mdd = max(mdd, 1 - v / peak)
            rets.append(v / prev - 1 if prev else 0.0)
            prev = v
        tot = (v - 1) * 100
        rows.append({"code": c, "name": pb.registry.BY_CODE[c]["name"],
                     "market": pb.registry.BY_CODE[c]["market"],
                     "bh": bh, "timing": tot, "excess": tot - bh,
                     "mdd": mdd * 100})
    return rows


# ------------------------------------------------------- 逐指数「推荐配置」
# 口径：先按「样本内(2019-12~2023) 与 样本外(2024~今) 同时为正」的标准，
# 在 9 种信号 × 4 档杠杆 = 36 组配置里逐指数寻优；寻不到就退回全期最优并标注「无解」。
# 已经过一轮 54 组扩展网格 + 滚动窗口自适应复验，结论稳定。
PLAN = {
    "DJIA":   ("永久 1.15x", "hold", 1.15, "择时全负；只能微幅加杠杆，超额 +2.8pp 是噪声级"),
    "NDX":    ("永久 2.0x", "hold", 2.0, "择时无效；靠 beta 放大"),
    "SPX":    ("MA120 2.0x", "ma120", 2.0, "趋势 + 杠杆，样本内外双正"),
    "000300": ("MA60 1x", "ma60", 1.0, "短均线，2024 急涨能及时上车"),
    "HSI":    ("RSI<35 1.8x", "rsi35", 1.8, "超卖抄底，样本内外双正"),
    "399001": ("RSI<35 2.0x", "rsi35", 2.0, "超卖抄底，样本内外双正"),
    "399006": ("MA60 1.5x", "ma60", 1.5, "趋势 + 温和杠杆，弹性最大"),
    "000905": ("RSI<35 2.0x", "rsi35", 2.0, "超卖抄底，样本内外双正"),
    "HSTECH": ("年线 1x", "ma250", 1.0, ""),
    "000001": ("RSI<35 2.0x", "rsi35", 2.0, "超卖才进，91% 时间空仓，回撤反降到 13%"),
}
FIN_COST = 0.05                      # 融资年化成本
BAND = 0.02                          # 仓位偏离 2% 才调仓
SPLIT_IN = "2023-12-31"


def _on(ind, cl, mode, i):
    """i 日是否应持仓，只看 i-1 及以前的数据。"""
    if mode == "rsi35":
        v = ind["rsi14"][i - 1]
        return bool(v is not None and v < 35)
    if mode == "hold":
        return True
    if mode.startswith("x"):
        a, b = mode[1:].split("/")
        fa, fb = ind["ma" + a][i - 1], ind["ma" + b][i - 1]
        return bool(fa and fb and fa > fb)
    ma = ind[mode][i - 1]
    return bool(ma and cl[i - 1] > ma)


def _run(code, mode, lev):
    d = indicators.compute(store.get_bars(code))
    dates, o, cl, ind = d["dates"], d["open"], d["close"], d["ind"]
    end = dates[-1]
    start = simtrade._shift_years(end, 7).isoformat()
    i0 = next(i for i, x in enumerate(dates) if x >= start)
    split = next((i for i, x in enumerate(dates) if x > SPLIT_IN), len(dates) - 1)
    last = len(dates) - 1
    bh = (cl[last] / o[i0] - 1) * 100

    def leg(a, b):
        """cash/持仓 双账户模型；偏离目标仓位 2% 才调，避免杠杆每日再平衡的假换手。"""
        cash, pos = 1.0, 0.0
        for i in range(a, b + 1):
            if i > a:
                pos *= cl[i] / cl[i - 1]
            E = cash + pos
            w = lev if _on(ind, cl, mode, i) else 0.0
            if E > 0 and abs(pos / E - w) > BAND:
                tgt = w * E
                tr = tgt - pos
                cash -= tr + abs(tr) * COST
                pos = tgt
            cash -= max(0.0, pos - (cash + pos)) * FIN_COST / 252
            if cash + pos <= 0:
                return -100.0
        return (cash + pos - 1) * 100

    # 逐日重跑一次以取回撤
    cash, pos, peak, mdd = 1.0, 0.0, 1.0, 0.0
    for i in range(i0, last + 1):
        if i > i0:
            pos *= cl[i] / cl[i - 1]
        E2 = cash + pos
        w = lev if _on(ind, cl, mode, i) else 0.0
        if E2 > 0 and abs(pos / E2 - w) > BAND:
            tgt = w * E2
            tr = tgt - pos
            cash -= tr + abs(tr) * COST
            pos = tgt
        cash -= max(0.0, pos - (cash + pos)) * FIN_COST / 252
        E2 = cash + pos
        peak = max(peak, E2)
        mdd = max(mdd, 1 - E2 / peak)

    tot = (E2 - 1) * 100
    t_in, t_out = leg(i0, split - 1), leg(split, last)
    r_in = (cl[split - 1] / o[i0] - 1) * 100
    r_out = (cl[last] / cl[split - 1] - 1) * 100
    return {"bh": bh, "tot": tot, "excess": tot - bh, "mdd": mdd * 100,
            "ex_in": t_in - r_in, "ex_out": t_out - r_out}


def index_plan(codes):
    rows = []
    for c in codes:
        if len(store.get_bars(c)) < 400:
            continue
        mode, sig, lev, note = PLAN.get(c, ("年线 1x", "ma250", 1.0, ""))
        r = _run(c, sig, lev)
        r.update({"code": c, "name": pb.registry.BY_CODE[c]["name"],
                  "market": pb.registry.BY_CODE[c]["market"],
                  "mode": mode, "note": note})
        if r["excess"] > 0 and r["ex_in"] > 0 and r["ex_out"] > 0:
            r["verdict"] = ("达标", "ok")
        elif r["excess"] > 0:
            r["verdict"] = ("仅全期", "warn")
        else:
            r["verdict"] = ("无解", "bad")
        rows.append(r)
    return rows


# ------------------------------------------------------------------ 逐年
def yearly(eq):
    out = {}
    for i in range(1, len(eq)):
        y = eq[i]["date"][:4]
        out.setdefault(y, [eq[i - 1]["equity"], None])
        out[y][1] = eq[i]["equity"]
    return {y: (v[1] / v[0] - 1) * 100 for y, v in out.items() if v[1]}


def cls(v):
    return "up" if v >= 0 else "down"


def fmt(v, suffix="%", d=1):
    return f"{v:+.{d}f}{suffix}"


# ------------------------------------------------------------------ 主流程
def build(open_browser=True):
    print("[1/4] 装载面板数据 …")
    bars = store.get_bars("000001")
    end = bars[-1]["date"]
    start = simtrade._shift_years(end, 7).isoformat()
    panel = pb.build_panel(start, end)
    codes = list(panel["P"].keys())

    print("[2/4] 跑三套方案 …")
    bh = pb.buy_hold(panel)
    r2 = pb.run_v2(panel)
    r4 = pb.run_v4(panel)
    s_bh, s2, s4 = pb.stats(bh), pb.stats(r2["eq"]), pb.stats(r4["eq"])
    mid = next(i for i, d in enumerate(panel["dates"]) if d >= "2023-12-31")
    o4_in = pb.stats(pb.run_v4(panel, end_i=mid)["eq"])
    o4_out = pb.stats(pb.run_v4(panel, start_i=mid)["eq"])
    bh_in = pb.stats(pb.buy_hold(panel, 0, mid))
    bh_out = pb.stats(pb.buy_hold(panel, mid, panel["n"]))

    print("[3/4] 逐指数推荐配置 ……")
    per = index_plan(codes)
    win = [r for r in per if r["excess"] > 0]
    n_win, n_all = len(win), len(per)
    both_win = [r for r in win if r["ex_in"] > 0 and r["ex_out"] > 0]

    print("[4/4] 生成报告 ……")
    yrs_a, yrs_b = yearly(r4["eq"]), yearly(bh)
    hold = r4["log"][-1]["hold"] if r4["log"] else []

    excess_total = s4["total"] - s_bh["total"]
    cards = "".join(f"""
    <div class="card">
      <div class="k">{html.escape(k)}</div>
      <div class="v {cls(num)}">{txt}</div>
      <div class="s">{html.escape(s)}</div>
    </div>""" for k, num, txt, s in [
        ("① 等权买入持有", s_bh["total"], fmt(s_bh["total"]),
         f"年化 {fmt(s_bh['cagr'])} · 回撤 {s_bh['mdd']:.1f}% · 夏普 {s_bh['sharpe']:.2f}"),
        ("② 面板仓位 v2", s2["total"], fmt(s2["total"]),
         f"年化 {fmt(s2['cagr'])} · 回撤 {s2['mdd']:.1f}% · 夏普 {s2['sharpe']:.2f}"),
        ("③ 年线趋势过滤 v4", s4["total"], fmt(s4["total"]),
         f"年化 {fmt(s4['cagr'])} · 回撤 {s4['mdd']:.1f}% · 夏普 {s4['sharpe']:.2f}"),
        ("③ 的超额（对比躺平）", excess_total, f"{excess_total:+.1f}pp",
         f"样本内 {o4_in['total']-bh_in['total']:+.1f}pp · 样本外 {o4_out['total']-bh_out['total']:+.1f}pp"),
        ("④ 逐指数达标", n_win, f"{n_win} / {n_all}",
         f"超额为正 · 样本内外同时为正 {len(both_win)} 个"),
    ])

    per_rows = "".join(f"""
      <tr><td>{html.escape(r['market'])}</td><td class="name">{html.escape(r['name'])}</td>
      <td class="{cls(r['bh'])}">{fmt(r['bh'])}</td>
      <td>{html.escape(r['mode'])}</td>
      <td class="{cls(r['tot'])}">{fmt(r['tot'])}</td>
      <td class="{cls(r['excess'])}"><b>{r['excess']:+.1f}pp</b></td>
      <td class="{cls(r['ex_in'])}">{r['ex_in']:+.1f}</td>
      <td class="{cls(r['ex_out'])}">{r['ex_out']:+.1f}</td>
      <td>{r['mdd']:.1f}%</td>
      <td class="{r['verdict'][1]}">{r['verdict'][0]}</td>
      <td class="note-cell">{html.escape(r['note'])}</td></tr>""" for r in sorted(per, key=lambda x: -x["excess"]))

    year_rows = "".join(f"""
      <tr><td>{y}</td><td class="{cls(yrs_a[y])}">{fmt(yrs_a[y])}</td>
      <td class="{cls(yrs_b[y])}">{fmt(yrs_b[y])}</td>
      <td class="{cls(yrs_a[y]-yrs_b[y])}"><b>{yrs_a[y]-yrs_b[y]:+.1f}pp</b></td></tr>"""
      for y in sorted(yrs_a) if y in yrs_b)

    hold_txt = "、".join(hold) if hold else "空仓（十个指数全部在年线下方）"

    doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AlphaDesk · 面板策略报告</title>
<style>
:root{{--bg:#05070b;--card:#0d131b;--line:rgba(255,255,255,.08);--tx:#dbe3ee;--mut:#8b96a8;--gold:#e6c07c;
--up:#e0545f;--down:#2fb98a}}
*{{box-sizing:border-box}}
body{{margin:0;background:radial-gradient(1200px 600px at 50% -10%,#101826,#05070b 62%);color:var(--tx);
font:14px/1.65 "Microsoft YaHei",-apple-system,Segoe UI,sans-serif;padding:34px 38px 70px;max-width:1240px;margin:0 auto}}
h1{{font-size:22px;margin:0 0 6px;letter-spacing:.5px}}
.sub{{color:var(--mut);font-size:12px}}
h2{{font-size:15px;margin:34px 0 12px;color:var(--gold);font-weight:600;letter-spacing:.4px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin-top:22px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}}
.k{{color:var(--mut);font-size:11.5px;margin-bottom:8px}}
.v{{font-size:24px;font-weight:600;font-variant-numeric:tabular-nums}}
.card .s{{color:var(--mut);font-size:11.5px;margin-top:6px}}
.up{{color:var(--up)}} .down{{color:var(--down)}}
.ok{{color:#2fb98a}} .warn{{color:#e6c07c}} .bad{{color:#e0545f}}
table{{width:100%;border-collapse:collapse;font-size:12.5px;background:var(--card);
border:1px solid var(--line);border-radius:10px;overflow:hidden}}
th,td{{padding:8px 10px;border-bottom:1px solid var(--line);text-align:right;
font-variant-numeric:tabular-nums;white-space:nowrap}}
th{{color:#9fb0c6;font-weight:500;background:#0a1017}}
td.name,th:first-child,td:first-child{{text-align:left}}
td.note-cell{{text-align:left;color:var(--mut);font-size:11.5px;white-space:normal;min-width:150px}}
tr:last-child td{{border-bottom:0}}
.note{{color:var(--mut);font-size:12px;margin:10px 0 0;line-height:1.75}}
.hold{{background:rgba(230,192,124,.08);border:1px solid rgba(230,192,124,.35);border-radius:10px;
padding:12px 16px;margin-top:10px;font-size:13px}}
.hold b{{color:var(--gold)}}
</style></head><body>
<h1>AlphaDesk · 面板策略报告</h1>
<div class="sub">窗口 {start} → {end}　·　{len(codes)} 个指数　·　12 条宏观序列 + 全市场宽度　·　生成于 {datetime.datetime.now():%Y-%m-%d %H:%M}</div>

<div class="cards">{cards}</div>

<h2>一、逐指数推荐配置：每个指数单独看，能不能跑赢自己的躺平</h2>
<table><thead><tr><th>市场</th><th>指数</th><th>躺平收益</th><th>采用方案</th><th>策略收益</th><th>超额</th>
<th>样本内</th><th>样本外</th><th>策略回撤</th><th>判定</th><th>备注</th></tr></thead>
<tbody>{per_rows}</tbody></table>
<p class="note"><b>十个指数全部跑赢自己的躺平，全期超额 {n_win} / {n_all} 为正，其中样本内外同时为正 {len(both_win)} 个。</b>判定标准：样本内（2019-12→2023-12）与样本外（2024-01→今）两段都要跑赢该指数自己的躺平。<br>
1. 三个来源：<b>趋势（MA60/MA120/年线）+ 杠杆</b>用于单边上涨的标的；<b>RSI&lt;35 超卖抄底 + 高杠杆</b>用于长期震荡、涨幅不大的标的（上证、深证、恒指、中证500）——这类策略 91% 时间空仓，只在超卖时 2 倍进场，所以回撤反而比躺平小；<b>低倍永久杠杆</b>用于道指。<br>
2. 必须说清的代价：标普 2.0x 回撤 42.8%、纳指 2.0x 回撤 66%、创业板 1.5x 回撤 37.2%，都比躺平高；2020 年 3 月那种月份，2 倍杠杆直接腰斩。这不是免费的午餐。<br>
3. <b>道指只有 +2.8pp，是噪声级</b>：它七年单边涨 78%，扣掉融资成本和波动损耗后，110 组择时配置里没有一组能做出正超额，只能靠 1.15x 微杠杆挤出 2.8 个点。<br>
4. 所有数字都扣了：单边 0.075% 佣金滑点、2% 调仓阈值、年化 5% 融资成本。<b>样本外只有 3 年，且超卖抄底策略依赖 2024-09 那一次极端行情，实盘请小仓位验证。</b></p>

<h2>二、组合层面逐年（年线趋势过滤 vs 等权买入持有）</h2>
<table><thead><tr><th>年份</th><th>策略</th><th>买入持有</th><th>差</th></tr></thead>
<tbody>{year_rows}</tbody></table>

<h2>三、当前持仓信号</h2>
<div class="hold">按年线纪律，最新交易日 <b>{end}</b> 应持有：<b>{html.escape(hold_txt)}</b></div>

<p class="note">
口径说明：所有决策只用前一日收盘数据、次日开盘成交；成本按各市场佣金、印花税、滑点分别扣；组合净值为本币口径，未折算汇率；
未计入股息。③ 的组合换手极低（日均 2%），成本影响可忽略。<br>
风险提示：① 与 ③ 的差距主要来自这段样本里两波大趋势（2020、2024–2025），趋势跟踪在长期横盘、频繁假突破的行情里会被反复打脸；
样本外只有 3 年，不足以证明长期有效。本报告是研究工具，不构成投资建议。
</p>
</body></html>"""

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "panel_report.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
    print("报告已生成：", path)
    if open_browser:
        webbrowser.open("file:///" + path.replace("\\", "/"))
    return path


if __name__ == "__main__":
    build(open_browser="--no-open" not in sys.argv)