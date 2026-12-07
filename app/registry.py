# -*- coding: utf-8 -*-
"""指数清单、预警规则默认参数等静态配置。"""

INDICES = [
    # ---- A 股 ----
    {"code": "000001", "secid": "1.000001", "tx": "sh000001", "name": "上证指数", "market": "A股", "short": "SH"},
    {"code": "399001", "secid": "0.399001", "tx": "sz399001", "name": "深证成指", "market": "A股", "short": "SZ"},
    {"code": "000300", "secid": "1.000300", "tx": "sh000300", "name": "沪深300", "market": "A股", "short": "HS300"},
    {"code": "000905", "secid": "1.000905", "tx": "sh000905", "name": "中证500", "market": "A股", "short": "ZZ500"},
    {"code": "399006", "secid": "0.399006", "tx": "sz399006", "name": "创业板指", "market": "A股", "short": "CYB"},
    # ---- 港股 ----
    {"code": "HSI", "secid": "100.HSI", "tx": "hkHSI", "name": "恒生指数", "market": "港股", "short": "HSI"},
    {"code": "HSTECH", "secid": "124.HSTECH", "tx": "hkHSTECH", "name": "恒生科技", "market": "港股", "short": "HSTECH"},
    # ---- 美股 ----
    {"code": "DJIA", "secid": "100.DJIA", "tx": "us.DJI", "name": "道琼斯工业", "market": "美股", "short": "DJIA"},
    {"code": "NDX", "secid": "100.NDX", "tx": "us.IXIC", "name": "纳斯达克", "market": "美股", "short": "IXIC"},
    {"code": "SPX", "secid": "100.SPX", "tx": "us.INX", "name": "标普500", "market": "美股", "short": "SPX"},
]

BY_CODE = {i["code"]: i for i in INDICES}
MARKETS = ["A股", "港股", "美股"]

# 预警规则：id / 名称 / 默认阈值 / 是否可调阈值 / 说明
DEFAULT_RULES = {
    "ma20_cross": {"name": "MA20 均线突破", "threshold": None, "editable": False,
                   "desc": "收盘价上穿或下穿 20 日均线，中期趋势切换信号。"},
    "ma60_cross": {"name": "MA60 均线突破", "threshold": None, "editable": False,
                   "desc": "收盘价上穿或下穿 60 日均线，中期牛熊分水岭。"},
    "rsi_ob": {"name": "RSI 超买", "threshold": 70, "editable": True, "unit": "",
               "desc": "RSI14 高于阈值，短线过热，追高风险上升。"},
    "rsi_os": {"name": "RSI 超卖", "threshold": 30, "editable": True, "unit": "",
               "desc": "RSI14 低于阈值，短线超跌，存在反弹动能。"},
    "macd_cross": {"name": "MACD 金叉/死叉", "threshold": None, "editable": False,
                   "desc": "DIF 与 DEA 交叉，动量方向发生切换。"},
    "boll_break": {"name": "布林带突破", "threshold": None, "editable": False,
                   "desc": "收盘突破布林上轨/下轨，波动放大与极值区域。"},
    "drawdown": {"name": "高点回撤", "threshold": 8, "editable": True, "unit": "%",
                 "desc": "自 60 日最高点回撤超过阈值，趋势走弱预警。"},
    "daily_move": {"name": "单日异动", "threshold": 2.5, "editable": True, "unit": "%",
                   "desc": "单日涨跌幅超过阈值，可能有事件驱动。"},
    "vol_spike": {"name": "波动率飙升", "threshold": 30, "editable": True, "unit": "%",
                  "desc": "20 日年化波动率超过阈值，市场进入高波动状态。"},
    "pct_extreme": {"name": "250 日分位极值", "threshold": None, "editable": False,
                    "desc": "价格处于近 250 日区间 95% 以上或 5% 以下。"},
    "vol_surge": {"name": "成交量异动", "threshold": 1.8, "editable": True, "unit": "x",
                  "desc": "成交量超过 20 日均量的倍数阈值，资金关注度骤升。"},
    "price_line": {"name": "自定义预警线", "threshold": None, "editable": False,
                   "desc": "收盘价穿越用户设定的关键价位（支撑/压力）。"},
    "trin_panic": {"name": "TRIN 恐慌抛压", "threshold": 1.3, "editable": True, "unit": "x",
                   "desc": "TRIN（Arms 阿姆斯指数）高于阈值：下跌股的成交量明显集中，恐慌盘在释放，"
                            "极端读数后常见短线反抽。"},
    "trin_euphoria": {"name": "TRIN 过热", "threshold": 0.72, "editable": True, "unit": "x",
                      "desc": "TRIN 低于阈值：量能几乎全部挤在上涨股上，短线情绪过热，追高性价比下降。"},
    "breadth_weak": {"name": "市场宽度恶化", "threshold": 30, "editable": True, "unit": "%",
                     "desc": "核心指数中收盘站上 MA20 的比例低于阈值，说明上涨没有扩散、指数由少数权重股支撑。"},
}
