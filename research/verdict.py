"""回測結論分級（2026-12-13 Cody：「把話容易說滿的錯誤點記錄在工作流上面」，鐵律 8）。

研究／回測報結論前一律附這裡的等級；只有「可信」能說「有用／比較好」。
純函式：不連網、不碰 DB。

t 用「按月群集」：同一個月的樣本殘差先加總再平方，SE = sqrt(Σ_月 (Σ 殘差)²) / n。
同一個月重複的樣本（同檔連續幾週、同一波行情很多檔一起觸發）不會讓 t 假性變大。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

MIN_N = 30            # 少於這個 → 樣本太少
CREDIBLE_N = 100      # 「可信」至少要這麼多樣本
CREDIBLE_T = 2.0      # 「可信」|t| 門檻（含等號）

LABEL_TOO_FEW = "樣本太少"
LABEL_NO_EVIDENCE = "沒有證據"
LABEL_CREDIBLE = "可信"
LABEL_UNPROVEN = "方向一致、沒證實"

GRADE_KEYS = ("n", "mean", "t", "first_half_mean", "second_half_mean", "label")


def label_for(n: int, t: float, first_half_mean: float, second_half_mean: float) -> str:
    """等級規則（照順序判斷）：
    1. n < MIN_N → 樣本太少
    2. 兩半平均正負號不同 → 沒有證據（任一半是 0 或沒有樣本也算：方向沒有一致）
    3. |t| ≥ CREDIBLE_T 且 n ≥ CREDIBLE_N → 可信（走到這裡兩半一定同號）
    4. 其他 → 方向一致、沒證實
    """
    if n < MIN_N:
        return LABEL_TOO_FEW
    a, b = np.sign(first_half_mean), np.sign(second_half_mean)
    if not (np.isfinite(a) and np.isfinite(b)) or a * b <= 0:
        return LABEL_NO_EVIDENCE
    if np.isfinite(t) and abs(t) >= CREDIBLE_T and n >= CREDIBLE_N:
        return LABEL_CREDIBLE
    return LABEL_UNPROVEN


def _months(dates) -> pd.Series:
    return pd.Series(pd.to_datetime(pd.Series(dates).reset_index(drop=True))).dt.to_period("M")


def _clean(values, dates) -> tuple[pd.Series, pd.Series]:
    """values 跟 dates 任一邊缺值的樣本丟掉（反映在 n）。"""
    v = pd.to_numeric(pd.Series(values).reset_index(drop=True), errors="coerce")
    d = pd.Series(pd.to_datetime(pd.Series(dates).reset_index(drop=True)))
    if len(v) != len(d):
        raise ValueError(f"values 跟 dates 長度不同：{len(v)} vs {len(d)}")
    ok = v.notna() & d.notna() & np.isfinite(v.astype(float))
    return v[ok].astype(float).reset_index(drop=True), d[ok].reset_index(drop=True)


def cluster_t(values, dates) -> float:
    """平均 ≠ 0 的按月群集 t；不到兩個月（殘差加總恆為 0，只剩浮點誤差）或 SE=0 → NaN。"""
    v, d = _clean(values, dates)
    if len(v) == 0:
        return float("nan")
    e = (v - v.mean()).groupby(_months(d).values).sum()
    if len(e) < 2:
        return float("nan")
    se = np.sqrt((e ** 2).sum()) / len(v)
    return float(v.mean() / se) if se > 0 else float("nan")


def _halves(v: pd.Series, d: pd.Series, split) -> tuple[pd.Series, pd.Series]:
    """給 split：前半＝日期 < split，後半＝日期 ≥ split。
    沒給：切點＝樣本日期中位數，中位數那天算前半（全部同一天 → 後半沒有樣本 → 沒有證據）。"""
    if split is None:
        cut = d.sort_values().iloc[(len(d) - 1) // 2]
        return v[d <= cut], v[d > cut]
    cut = pd.Timestamp(split)
    return v[d < cut], v[d >= cut]


def grade(values, dates, split=None) -> dict:
    """values：每筆樣本的報酬（或超額報酬）；dates：訊號日。缺值先丟掉。
    split：前後半切點（預設樣本日期中位數：中位數那天算前半）。"""
    v, d = _clean(values, dates)
    n = len(v)
    if n == 0:
        return {"n": 0, "mean": float("nan"), "t": float("nan"), "first_half_mean": float("nan"),
                "second_half_mean": float("nan"), "label": LABEL_TOO_FEW}
    first, second = _halves(v, d, split)
    t = cluster_t(v, d)
    fm = float(first.mean()) if len(first) else float("nan")
    sm = float(second.mean()) if len(second) else float("nan")
    return {"n": n, "mean": float(v.mean()), "t": t, "first_half_mean": fm, "second_half_mean": sm,
            "label": label_for(n, t, fm, sm)}


def grade_diff(values, dates, is_a, split=None) -> dict:
    """兩組平均的差（A − B）分級：同一條迴歸 ret = a + b·[是A]，b 的按月群集 t。
    n 取兩組中較少的那組（門檻看小的那組，不讓大組撐場）；前後半各自算差。"""
    v = pd.to_numeric(pd.Series(values).reset_index(drop=True), errors="coerce")
    d = pd.Series(pd.to_datetime(pd.Series(dates).reset_index(drop=True)))
    a = pd.Series(is_a).reset_index(drop=True).astype(bool)
    ok = v.notna() & d.notna()
    v, d, a = v[ok].astype(float).reset_index(drop=True), d[ok].reset_index(drop=True), a[ok].reset_index(drop=True)
    n_a, n_b = int(a.sum()), int((~a).sum())
    out = {"n_a": n_a, "n_b": n_b, "n": min(n_a, n_b)}
    if n_a == 0 or n_b == 0:
        return {**out, "mean": float("nan"), "t": float("nan"), "first_half_mean": float("nan"),
                "second_half_mean": float("nan"), "label": LABEL_TOO_FEW}
    diff = v[a].mean() - v[~a].mean()
    x = a.astype(float) - a.mean()
    e = v - np.where(a, v[a].mean(), v[~a].mean())
    score = (x * e).groupby(_months(d).values).sum()
    se = np.sqrt((score ** 2).sum()) / (x ** 2).sum()
    t = float(diff / se) if len(score) >= 2 and se > 0 else float("nan")   # 不到兩個月：t 沒意義

    def half_diff(part: pd.Series) -> float:
        va, vb = part[a[part.index]], part[~a[part.index]]
        return float(va.mean() - vb.mean()) if len(va) and len(vb) else float("nan")

    first, second = _halves(v, d, split)
    fm, sm = half_diff(first), half_diff(second)
    return {**out, "mean": float(diff), "t": t, "first_half_mean": fm, "second_half_mean": sm,
            "label": label_for(out["n"], t, fm, sm)}


def grade_table(df: pd.DataFrame, value_col: str, date_col: str, group_cols, split=None) -> pd.DataFrame:
    """依 group_cols 分組各算 grade，回傳 group_cols + n, mean, t, first_half_mean, second_half_mean, label。"""
    cols = [group_cols] if isinstance(group_cols, str) else list(group_cols)
    rows = []
    for key, g in df.groupby(cols, sort=True, dropna=False):
        key = key if isinstance(key, tuple) else (key,)
        rows.append({**dict(zip(cols, key)), **grade(g[value_col], g[date_col], split)})
    return pd.DataFrame(rows, columns=[*cols, *GRADE_KEYS])
