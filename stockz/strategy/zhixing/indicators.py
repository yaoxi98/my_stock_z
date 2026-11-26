"""
通达信公式 → Python 指标计算

实现砖形图、知行趋势线、多空线等核心指标
所有计算使用 pandas/numpy，不依赖 qlib/ML 框架
"""

import numpy as np
import pandas as pd


def tdx_sma(arr: np.ndarray, n: int, m: int) -> np.ndarray:
    """
    通达信 SMA(X, N, M) 递推实现

    递推公式: result[i] = result[i-1] * (N-M)/N + arr[i] * M/N
    等价于 pandas EWM with alpha=M/N, adjust=False（NaN 视为 0 处理）

    用 pandas EWM 替代 Python 循环：向量化实现，性能提升 100x+
    语义等价证明：EWM(alpha=M/N, adjust=False) ⟺ result[i] = result[i-1]*(1-α) + arr[i]*α
    """
    if len(arr) == 0:
        return np.empty(0, dtype=float)
    s = pd.Series(arr, dtype=float).fillna(0.0)
    return s.ewm(alpha=m / n, adjust=False).mean().values


def compute_brick(
    df: pd.DataFrame,
    window: int = 4,
    threshold: float = 4.0,
) -> pd.DataFrame:
    """
    计算砖形图指标

    输入 df 必须包含列: high, low, close，且已按 date 升序排列（单只股票）

    通达信原始公式:
        VAR1A = (HHV(HIGH,4) - CLOSE) / (HHV(HIGH,4) - LLV(LOW,4)) * 100 - 90
        VAR2A = SMA(VAR1A,4,1) + 100
        VAR3A = (CLOSE - LLV(LOW,4)) / (HHV(HIGH,4) - LLV(LOW,4)) * 100
        VAR4A = SMA(VAR3A,6,1)
        VAR5A = SMA(VAR4A,6,1) + 100
        VAR6A = VAR5A - VAR2A
        砖型图 = IF(VAR6A>4, VAR6A-4, 0)
        CC = 前一天不是红砖 AND 今天是红砖（由绿转红）

    新增列:
        brick_value      砖形图数值（>0 红砖，=0 绿砖）
        cc               由绿转红买入信号（True/False）
        prev_green_value 前一天绿砖强度（用于硬约束4）
    """
    df = df.copy()
    high = df["high"].values
    low = df["low"].values
    close = df["close"].values

    # HHV(HIGH, window) 和 LLV(LOW, window)
    high_s = pd.Series(high)
    low_s = pd.Series(low)
    hhv = high_s.rolling(window, min_periods=1).max().values
    llv = low_s.rolling(window, min_periods=1).min().values

    spread = hhv - llv
    # 避免除零
    spread = np.where(spread < 1e-10, 1e-10, spread)

    # VAR1A
    var1a = (hhv - close) / spread * 100 - 90
    # VAR2A = SMA(VAR1A, 4, 1) + 100
    var2a = tdx_sma(var1a, 4, 1) + 100
    # VAR3A
    var3a = (close - llv) / spread * 100
    # VAR4A = SMA(VAR3A, 6, 1)
    var4a = tdx_sma(var3a, 6, 1)
    # VAR5A = SMA(VAR4A, 6, 1) + 100
    var5a = tdx_sma(var4a, 6, 1) + 100
    # VAR6A
    var6a = var5a - var2a

    # 砖形图
    brick = np.maximum(var6a - threshold, 0.0)

    df["brick_value"] = brick

    # 原始通达信公式的 AA/BB/CC:
    #   AA := REF(砖型图,1) < 砖型图    -> 今天砖形图 > 昨天（红砖：砖形图上涨）
    #   BB := REF(砖型图,1) > 砖型图    -> 今天砖形图 < 昨天（绿砖：砖形图下跌）
    #   CC := REF(AA,1)=0 AND AA=1      -> 昨天不上涨，今天上涨（底部反转买入信号）
    prev_brick = np.roll(brick, 1)
    prev_brick[0] = brick[0]
    prev2_brick = np.roll(brick, 2)
    prev2_brick[:2] = brick[0]

    aa = brick > prev_brick  # 今天砖形图 > 昨天
    prev_aa = np.roll(aa, 1)
    prev_aa[0] = False

    cc = (~prev_aa) & aa     # 昨天不上涨 AND 今天上涨
    df["cc"] = cc

    # 硬约束4: 今日红砖长度 > 昨日绿砖长度 × ratio
    # 今日红砖长度 = brick[t] - brick[t-1]  （CC为True时 > 0）
    # 昨日绿砖长度 = brick[t-2] - brick[t-1]（昨天是绿砖下跌，t-2 > t-1）
    red_brick_len = brick - prev_brick                          # 今日增量
    green_brick_len = np.maximum(prev2_brick - prev_brick, 0)  # 昨日降幅（≥0）
    df["red_brick_len"] = red_brick_len
    df["prev_green_value"] = green_brick_len

    return df


def compute_trend_lines(
    df: pd.DataFrame,
    ema_period: int = 10,
    ma_periods: list | None = None,
) -> pd.DataFrame:
    """
    计算知行短期趋势线和多空线

    知行短期趋势线 = EMA(EMA(close, ema_period), ema_period)
    知行多空线 = mean(MA_m1, MA_m2, MA_m3, MA_m4)

    新增列:
        trend_line      知行短期趋势线
        multi_ma_line   知行多空线

    Note:
        ma_periods 默认 [5,10,20,60]（通用回退值）。
        知行砖形图策略应传入 [14, 28, 57, 114]（见 zhixing_strategy/config.yaml）。
    """
    if ma_periods is None:
        ma_periods = [5, 10, 20, 60]

    df = df.copy()
    close = df["close"]

    # 双重 EMA（短期趋势线）
    ema1 = close.ewm(span=ema_period, adjust=False).mean()
    ema2 = ema1.ewm(span=ema_period, adjust=False).mean()
    df["trend_line"] = ema2

    # 多均线均值（多空线）
    ma_cols = []
    for p in ma_periods:
        col = f"_ma{p}"
        df[col] = close.rolling(p, min_periods=p).mean()
        ma_cols.append(col)

    df["multi_ma_line"] = df[ma_cols].mean(axis=1)

    # 清理临时列
    df.drop(columns=ma_cols, inplace=True)

    return df


def _rolling_time_slope(y: pd.Series, window: int) -> pd.Series:
    """滚动线性回归斜率，x 为窗口内位置 0..window-1（等价于原 polyfit 实现）

    slope = Σ(i-i̅)·y_i / Σ(i-i̅)²，i̅ 为窗口内位置均值（k-(window-1)/2）
    """
    yv = y.to_numpy(dtype=float)
    idx = np.arange(len(yv), dtype=float)
    s1 = pd.Series(yv).rolling(window, min_periods=window).sum().to_numpy()
    s2 = pd.Series(idx * yv).rolling(window, min_periods=window).sum().to_numpy()
    var_x = window * (window ** 2 - 1) / 12.0
    x_mean = idx - (window - 1) / 2.0
    return pd.Series((s2 - x_mean * s1) / var_x, index=y.index)


def _rolling_ols_slope(x: pd.Series, y: pd.Series, window: int) -> pd.Series:
    """滚动一元线性回归斜率（x 为自变量，y 为因变量），等价于逐窗口 polyfit

    斜率是否有效沿用原实现：x 的标准差 < 1e-10 时返回 NaN
    """
    xv = x.to_numpy(dtype=float)
    yv = y.to_numpy(dtype=float)
    xs = pd.Series(xv)
    ys = pd.Series(yv)
    sx = xs.rolling(window, min_periods=window).sum()
    sy = ys.rolling(window, min_periods=window).sum()
    sxx = (xs * xs).rolling(window, min_periods=window).sum()
    sxy = (xs * ys).rolling(window, min_periods=window).sum()
    denom = window * sxx - sx * sx
    slope = (window * sxy - sx * sy) / denom.replace(0, np.nan)
    var = sxx / window - (sx / window) ** 2
    # 用原始索引返回，避免调用方 df 索引非 0..n-1 时赋值错位
    return pd.Series(slope.where(var > 1e-20).to_numpy(), index=x.index)


def compute_soft_factors(df: pd.DataFrame, window: int = 10) -> pd.DataFrame:
    """
    计算软约束评分及 ML 特征所需的辅助指标
    """
    df = df.copy()

    # 量价相关（滚动 Pearson 近似）
    pct = df["pct_change"] if "pct_change" in df.columns else df["close"].pct_change() * 100
    vol = df["volume"]
    df["vol_price_corr"] = vol.rolling(window, min_periods=3).corr(pct)

    # 上影线比率
    spread = df["high"] - df["low"]
    spread = spread.where(spread > 1e-10, 1e-10)
    df["upper_shadow_ratio"] = (df["high"] - df["close"]) / spread

    # 距趋势线比率（需先计算 trend_line）
    if "trend_line" in df.columns:
        df["close_vs_trend"] = ((df["close"] / df["trend_line"]) - 1).abs()
    else:
        df["close_vs_trend"] = 0.05

    # --- ML 衍生特征 ---

    # 红砖/绿砖比值（连续值，前绿砖=0时退化为红砖长度）
    if "prev_green_value" in df.columns and "red_brick_len" in df.columns:
        safe_green = df["prev_green_value"].replace(0, np.nan)
        df["brick_ratio"] = (df["red_brick_len"] / safe_green).fillna(df["red_brick_len"])
    else:
        df["brick_ratio"] = np.nan

    # 收盘价偏离多空线（正值=在多空线上方，趋势更强）
    if "multi_ma_line" in df.columns:
        df["close_vs_multi_ma"] = df["close"] / df["multi_ma_line"] - 1
        # 趋势线相对多空线位置
        if "trend_line" in df.columns:
            df["trend_vs_multi_ma"] = df["trend_line"] / df["multi_ma_line"] - 1
        else:
            df["trend_vs_multi_ma"] = np.nan
    else:
        df["close_vs_multi_ma"] = np.nan
        df["trend_vs_multi_ma"] = np.nan

    # 多周期动量
    df["ret_5d"]  = df["close"].pct_change(5)
    df["ret_10d"] = df["close"].pct_change(10)
    df["ret_20d"] = df["close"].pct_change(20)
    df["ret_60d"] = df["close"].pct_change(60)

    # 量能加速度：近5/10日均量 / 近20日均量
    vol5  = df["volume"].rolling(5,  min_periods=3).mean()
    vol10 = df["volume"].rolling(10, min_periods=5).mean()
    vol20 = df["volume"].rolling(20, min_periods=10).mean()
    safe_vol20 = vol20.replace(0, np.nan)
    df["vol_ratio_5d"]  = vol5  / safe_vol20
    df["vol_ratio_10d"] = vol10 / safe_vol20

    # 波动率：近20日收益率标准差（年化前的日频）
    daily_ret = df["close"].pct_change()
    df["realized_vol_20d"] = daily_ret.rolling(20, min_periods=10).std()

    # ATR（平均真实波幅，归一化到收盘价）
    prev_close = df["close"].shift(1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev_close).abs(),
        (df["low"]  - prev_close).abs(),
    ], axis=1).max(axis=1)
    atr14 = tr.rolling(14, min_periods=7).mean()
    df["atr_pct"] = atr14 / df["close"].replace(0, np.nan)

    # 价格位置：收盘价距 N 日高点的回撤幅度
    high_20  = df["high"].rolling(20,  min_periods=10).max()
    high_60  = df["high"].rolling(60,  min_periods=30).max()
    high_252 = df["high"].rolling(252, min_periods=60).max()
    df["dist_from_high_20"]  = df["close"] / high_20.replace(0, np.nan)  - 1
    df["dist_from_high_60"]  = df["close"] / high_60.replace(0, np.nan)  - 1
    df["dist_from_high_252"] = df["close"] / high_252.replace(0, np.nan) - 1

    # K线形态：下影线比率（越大越好，反映买盘承接）
    spread_safe = (df["high"] - df["low"]).where(lambda s: s > 1e-10, 1e-10)
    df["lower_shadow_ratio"] = (df["close"] - df["low"]) / spread_safe

    # K线实体比率
    df["body_ratio"] = (df["close"] - df["open"]).abs() / spread_safe

    # qlib Alpha158 风格因子（pandas 实现）
    # -------------------------------------------
    # RSRS：近 N 日 high 对 low 的线性回归斜率（阻力支撑相对强度）
    # 用滚动求和闭式解替代逐行 polyfit（等价，但快两个数量级）
    df["rsrs_slope"] = _rolling_ols_slope(df["low"], df["high"], window=18)

    # 5日收益率偏度（Alpha158: Skew(close, 5)）
    df["skew_5d"] = daily_ret.rolling(5, min_periods=3).skew()

    # 最大单日涨幅 / 最大单日跌幅（5日窗口，Alpha158: Max/Min）
    df["max_ret_5d"] = daily_ret.rolling(5, min_periods=3).max()
    df["min_ret_5d"] = daily_ret.rolling(5, min_periods=3).min()

    # 线性回归斜率（收盘价序列，Alpha158: Slope）
    for w in (5, 20):
        slope = _rolling_time_slope(df["close"], window=w)
        mean = df["close"].rolling(w, min_periods=w).mean()
        df[f"slope_close_{w}d"] = slope / (mean + 1e-10)

    return df


def compute_max_vol_bearish(df: pd.DataFrame, window: int = 30) -> pd.DataFrame:
    """
    硬约束6辅助指标：近 window 个交易日内，成交量最大的 K 线是否为大阴线

    大阴线定义：close / open - 1 < -3%

    新增列:
        max_vol_30d_is_bearish  布尔值，True=近30日放量最大的K线是大阴线
    """
    df = df.copy()
    vol = df["volume"].values
    # 避免 open=0 导致除零（数据异常时退化为不触发）
    safe_open = np.where(df["open"].values > 0, df["open"].values, np.nan)
    bearish = (df["close"].values / safe_open - 1) < -0.03

    n = len(vol)
    result = np.zeros(n, dtype=bool)
    for i in range(n):
        start = max(0, i - window + 1)
        max_pos = int(np.argmax(vol[start:i + 1]))
        result[i] = bool(bearish[start + max_pos])

    df["max_vol_30d_is_bearish"] = result
    return df


def compute_all_indicators(
    df: pd.DataFrame,
    brick_window: int = 4,
    brick_threshold: float = 4.0,
    ema_period: int = 10,
    ma_periods: list | None = None,
    soft_window: int = 10,
) -> pd.DataFrame:
    """
    计算全部指标（砖形图 + 趋势线 + 软约束因子）

    输入为单只股票的历史数据，已按 date 升序排列
    """
    if ma_periods is None:
        ma_periods = [5, 10, 20, 60]

    df = compute_brick(df, window=brick_window, threshold=brick_threshold)
    df = compute_trend_lines(df, ema_period=ema_period, ma_periods=ma_periods)
    df = compute_soft_factors(df, window=soft_window)
    df = compute_max_vol_bearish(df, window=30)
    return df
