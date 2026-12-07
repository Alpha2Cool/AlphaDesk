# -*- coding: utf-8 -*-
"""
多模型统计外推 + 滚动回测加权，输出未来 N 个交易日的价格路径与概率区间。
说明：这是基于历史统计的外推模型，不是投资建议，也不构成收益承诺。
"""
import math
from datetime import date, timedelta
from statistics import mean, pstdev, NormalDist

MODEL_NAMES = {
    "momentum": "动量外推",
    "trend": "趋势回归",
    "reversion": "均值回归",
    "ar1": "AR(1) 自回归",
    "blend": "多周期动量",
    "cross": "跨资产回归",
}
SHRINK = 0.65


def _lr(closes):
    return [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1] > 0]


def _cap(x, lim):
    return max(-lim, min(lim, x))


def _paths(closes, h):
    """各模型未来 h 日的累计对数收益路径。"""
    lr = _lr(closes)
    out = {}
    if len(lr) < 30:
        return out

    # 1) 动量外推：近 60 日平均日收益
    mu = mean(lr[-60:]) * SHRINK if len(lr) >= 60 else mean(lr) * SHRINK
    mu = _cap(mu, 0.0022)
    out["momentum"] = [mu * (k + 1) for k in range(h)]

    # 2) 趋势回归：近 120 日对数价格 OLS 斜率
    n = min(120, len(closes))
    ys = [math.log(x) for x in closes[-n:]]
    xs = list(range(n))
    xm, ym = mean(xs), mean(ys)
    var = sum((x - xm) ** 2 for x in xs)
    slope = sum((xs[i] - xm) * (ys[i] - ym) for i in range(n)) / var if var else 0.0
    slope = _cap(slope * 0.5, 0.0026)
    out["trend"] = [slope * (k + 1) for k in range(h)]

    # 3) 均值回归：向 60 日均线收敛
    ma60 = mean(closes[-60:]) if len(closes) >= 60 else mean(closes)
    gap = _cap(math.log(ma60 / closes[-1]), 0.18)
    out["reversion"] = [gap * (1 - math.exp(-(k + 1) / 22)) * 0.55 for k in range(h)]

    # 4) AR(1) 自回归
    if len(lr) >= 60:
        x, y = lr[-250:-1], lr[-249:]
        xm2, ym2 = mean(x), mean(y)
        den = sum((v - xm2) ** 2 for v in x)
        b = sum((x[i] - xm2) * (y[i] - ym2) for i in range(len(x))) / den if den else 0.0
        b = min(max(b, -0.6), 0.5)
        a = ym2 - b * xm2
        cur = lr[-1]
        acc, path = 0.0, []
        for k in range(h):
            cur = a + b * cur
            acc += _cap(cur, 0.03)
            path.append(acc)
        out["ar1"] = path

    # 5) 多周期动量加权（半衰）
    def mom(nn):
        return math.log(closes[-1] / closes[-1 - nn]) if len(closes) > nn and closes[-1 - nn] > 0 else 0.0
    daily = 0.5 * mom(20) / 20 + 0.3 * mom(60) / 60 + 0.2 * mom(120) / 120
    daily = _cap(daily * 0.7, 0.0024)
    out["blend"] = [daily * (k + 1) for k in range(h)]
    return out


def _backtest(closes, h=5, samples=120):
    """滚动回测：每个模型在历史时点的 h 日预测准确率与误差。"""
    keys = list(MODEL_NAMES.keys())
    hit = {k: 0 for k in keys}
    err = {k: [] for k in keys}
    cnt = 0
    end = len(closes) - h
    start = max(260, end - samples)
    for t in range(start, end):
        preds = _paths(closes[:t + 1], h)
        if not preds:
            continue
        actual = math.log(closes[t + h] / closes[t])
        cnt += 1
        for k in keys:
            if k not in preds:
                continue
            p = preds[k][-1]
            if (p > 0) == (actual > 0):
                hit[k] += 1
            err[k].append(abs(p - actual))
    res = {}
    for k in keys:
        if cnt and err[k]:
            res[k] = {"acc": hit[k] / cnt, "mape": mean(err[k]), "errs": err[k]}
    return res, cnt


def _ridge(X, y, lam=0.9):
    """带轻微 L2 的线性回归（正规方程 + 高斯消元），X 首列为截距。"""
    k = len(X[0])
    A = [[0.0] * k for _ in range(k)]
    b = [0.0] * k
    for r in range(len(X)):
        xr = X[r]
        yr = y[r]
        for i in range(k):
            b[i] += xr[i] * yr
            xi = xr[i]
            Ai = A[i]
            for j in range(k):
                Ai[j] += xi * xr[j]
    for i in range(1, k):
        A[i][i] += lam
    for c in range(k):
        p = max(range(c, k), key=lambda r: abs(A[r][c]))
        if abs(A[p][c]) < 1e-12:
            return None
        if p != c:
            A[p], A[c] = A[c], A[p]
            b[p], b[c] = b[c], b[p]
        pv = A[c][c]
        Ac = A[c]
        for j in range(c, k):
            Ac[j] /= pv
        b[c] /= pv
        for r in range(k):
            if r != c and A[r][c]:
                f = A[r][c]
                Ar = A[r]
                for j in range(c, k):
                    Ar[j] -= f * Ac[j]
                b[r] -= f * b[c]
    return b


def _cross_predict(feats, closes, end_idx, win=420, lam=1.2):
    """用跨资产特征（铜 / 原油 20 日收益、VIX 20 日变化、铜金比）预测 20 日前瞻收益。"""
    if not feats or end_idx >= len(feats) or feats[end_idx] is None:
        return None
    lo = max(0, end_idx - win)
    rows, ys = [], []
    for s in range(lo, end_idx - 19):
        f = feats[s] if s < len(feats) else None
        if f is None or s + 20 >= len(closes):
            continue
        rows.append(f)
        ys.append(math.log(closes[s + 20] / closes[s]))
    if len(rows) < 80:
        return None
    k = len(rows[0])
    mu = [mean([r[i] for r in rows]) for i in range(k)]
    sd = [pstdev([r[i] for r in rows]) or 1e-6 for i in range(k)]
    X = [[1.0] + [(r[i] - mu[i]) / sd[i] for i in range(k)] for r in rows]
    beta = _ridge(X, ys, lam)
    if beta is None:
        return None
    x = [1.0] + [(feats[end_idx][i] - mu[i]) / sd[i] for i in range(k)]
    return _cap(sum(x[i] * beta[i] for i in range(len(beta))), 0.30)


def _cross_backtest(feats, closes, h=5, samples=20, step=20):
    if not feats:
        return None
    end = len(closes) - h
    start = max(300, end - samples * step)
    hit, err = 0, []
    cnt = 0
    for t in range(start, end, step):
        p20 = _cross_predict(feats, closes, t, win=400)
        if p20 is None:
            continue
        p = p20 * h / 20.0
        actual = math.log(closes[t + h] / closes[t])
        cnt += 1
        if (p > 0) == (actual > 0):
            hit += 1
        err.append(abs(p - actual))
    if cnt < 8 or not err:
        return None
    return {"acc": hit / cnt, "mape": mean(err), "errs": err, "samples": cnt}


def forecast(closes, last_date, horizon=20, feats=None):
    if len(closes) < 150:
        return {"error": "历史数据不足，无法建模"}

    preds = _paths(closes, horizon)
    bt, samples = _backtest(closes, 5)

    cross_info = None
    if feats and len(feats) == len(closes):
        p20 = _cross_predict(feats, closes, len(closes) - 1)
        if p20 is not None:
            preds["cross"] = [p20 * (k + 1) / 20.0 for k in range(horizon)]
            cb = _cross_backtest(feats, closes, 5)
            if cb:
                # 样本外方向命中低于 45% 不纳入合成，避免拖累整体
                if cb["acc"] >= 0.45:
                    bt["cross"] = cb
                    cross_info = {"acc": round(cb["acc"] * 100, 1), "used": True, "samples": cb.get("samples")}
                else:
                    preds.pop("cross", None)
                    cross_info = {"acc": round(cb["acc"] * 100, 1), "used": False, "samples": cb.get("samples")}

    # 权重：方向准确率 ^ 2，按误差做惩罚
    weights, raw = {}, {}
    for k, p in preds.items():
        info = bt.get(k, {"acc": 0.5, "mape": 0.02})
        raw[k] = (0.15 + info["acc"]) ** 2 / (0.004 + info["mape"] * 8)
    total = sum(raw.values()) or 1.0
    for k in raw:
        weights[k] = raw[k] / total

    ens = [sum(preds[k][i] * weights.get(k, 0) for k in preds) for i in range(horizon)]

    # 残差波动：用回测的 5 日误差标准差放大到 h 日
    all_err = []
    for k in preds:
        if k in bt:
            all_err.extend(bt[k]["errs"])
    sigma5 = pstdev(all_err) if len(all_err) > 3 else 0.02
    sigma = sigma5 * math.sqrt(horizon / 5.0)
    sigma = max(0.008 * math.sqrt(horizon / 5.0), min(sigma, 0.25))

    nd = NormalDist()
    z = {10: -nd.inv_cdf(0.10), 25: -nd.inv_cdf(0.25)}

    # 未来交易日（跳过周末，未扣除两地节假日，仅作时间轴）
    fut, d = [], last_date
    if isinstance(d, str):
        d = date.fromisoformat(d)
    while len(fut) < horizon:
        d += timedelta(days=1)
        if d.weekday() < 5:
            fut.append(d.isoformat())

    path = []
    for i in range(horizon):
        mid = ens[i]
        path.append({
            "date": fut[i],
            "mid": round(closes[-1] * math.exp(mid), 2),
            "p10": round(closes[-1] * math.exp(mid - z[10] * sigma * math.sqrt((i + 1) / horizon)), 2),
            "p25": round(closes[-1] * math.exp(mid - z[25] * sigma * math.sqrt((i + 1) / horizon)), 2),
            "p75": round(closes[-1] * math.exp(mid + z[25] * sigma * math.sqrt((i + 1) / horizon)), 2),
            "p90": round(closes[-1] * math.exp(mid + z[10] * sigma * math.sqrt((i + 1) / horizon)), 2),
        })

    end_mid = closes[-1] * math.exp(ens[-1])
    end_lo = closes[-1] * math.exp(ens[-1] - z[10] * sigma)
    end_hi = closes[-1] * math.exp(ens[-1] + z[10] * sigma)
    prob_up = nd.cdf(ens[-1] / sigma) * 100 if sigma else 50.0

    acc = sum(bt[k]["acc"] * weights[k] for k in bt) if bt else 0.5
    disp = pstdev([p[-1] for p in preds.values()]) if len(preds) > 1 else 0.0
    conf = max(18, min(92, acc * 68 + (1 - min(disp / 0.06, 1)) * 26 + 4))

    models = [{
        "key": k, "name": MODEL_NAMES.get(k, k), "weight": round(weights[k], 3),
        "acc": round(bt.get(k, {}).get("acc", 0.5) * 100, 1),
        "mape": round(bt.get(k, {}).get("mape", 0) * 100, 2),
    } for k in sorted(weights, key=lambda x: -weights[x])]

    return {
        "horizon": horizon,
        "last_date": str(last_date),
        "last_close": round(closes[-1], 2),
        "path": path,
        "end": {"mid": round(end_mid, 2), "lo": round(end_lo, 2), "hi": round(end_hi, 2),
                "ret": round((end_mid / closes[-1] - 1) * 100, 2),
                "range": round((end_hi / end_lo - 1) * 100, 2)},
        "prob_up": round(prob_up, 1),
        "confidence": round(conf, 1),
        "sigma": round(sigma * 100, 2),
        "models": models,
        "backtest": {"samples": samples, "hit": round(acc * 100, 1),
                     "mape": round(mean([bt[k]["mape"] for k in bt]) * 100, 2) if bt else 0},
        "cross_model": cross_info,
        "disclaimer": "统计外推，非投资建议",
    }
