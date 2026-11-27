"""选股结果 → 飞书文本报告

收盘后（官方日线）和尾盘（盘中快照）两条链路共用同一套排版，避免两处各写一份
导致口径/格式漂移。
"""
import sqlite3

import pandas as pd

from stockz.utils.config import get_db_path

TITLE = "知行选股-砖型图战法"
DISCLAIMER = "仅供研究，不构成投资建议"


def enrich_signals(signals: pd.DataFrame, date: str) -> pd.DataFrame:
    """给信号补名称/行业/收盘/涨幅/成交额/换手率（信号本身只有 date/code/score）"""
    if signals.empty:
        return signals
    conn = sqlite3.connect(get_db_path())
    try:
        codes = tuple(signals["code"])
        placeholders = ",".join("?" * len(codes))
        rows = pd.read_sql(
            f"""SELECT h.code, b.name, b.industry, h.close, h.pct_change,
                       h.amount / 100000.0 AS amount_yi, h.turnover
                FROM stock_history h
                LEFT JOIN stock_basic b ON b.code = h.code
                WHERE h.date = ? AND h.code IN ({placeholders})""",
            conn,
            params=[date, *codes],
        )
    finally:
        conn.close()
    return signals.merge(rows, on="code", how="left")


def enrich_with_quotes(signals: pd.DataFrame, quotes: pd.DataFrame) -> pd.DataFrame:
    """用盘中快照补名称/行业/收盘/涨幅/成交额

    收盘后、官方日线还没入库时，stock_history 里没有当天的行，只能靠快照；
    名称和行业仍然从 stock_basic 补（基础信息每天不变）。

    Args:
        quotes: columns = [code, close, pct_change, amount, turnover]，
                amount 单位与库内一致（千元）
    """
    if signals.empty:
        return signals

    conn = sqlite3.connect(get_db_path())
    try:
        codes = tuple(signals["code"])
        placeholders = ",".join("?" * len(codes))
        base = pd.read_sql(
            f"SELECT code, name, industry FROM stock_basic WHERE code IN ({placeholders})",
            conn,
            params=list(codes),
        )
    finally:
        conn.close()

    q = quotes[["code", "close", "pct_change", "amount", "turnover"]].copy()
    q["amount_yi"] = q["amount"] / 100000.0
    return signals.merge(q, on="code", how="left").merge(base, on="code", how="left")


def timing_line(timing: float | None, index_name: str = "沪深300") -> str:
    """大盘择时结论"""
    if timing is None:
        return f"⚠️ 大盘择时：{index_name} 指数特征缺失，无法判断"
    if timing < 0:
        return (
            f"⚠️ 大盘择时：{index_name} 空头（趋势线低于多空线 {abs(timing) * 100:.2f}%），"
            "按策略规则不开新仓"
        )
    return f"✅ 大盘择时：{index_name} 多头（趋势线高于多空线 {timing * 100:.2f}%），允许开仓"


def build_signal_report(
    df: pd.DataFrame,
    date: str,
    timing: float | None = None,
    top: int = 10,
    source_note: str = "数据源：本地 stock.db",
    snapshot: bool = False,
) -> str:
    """拼飞书文本消息

    Args:
        df: 已 enrich 的信号（至少含 code/score，理想上带 name/close/...）
        timing: 市场择时值（<0 空头）
        snapshot: 是否为盘中快照（未完成 K 线），会附加提示
    """
    if df.empty:
        return f"{TITLE} · {date}\n\n今日无信号"

    df = df.sort_values("score", ascending=False).head(top)
    lines = [f"{TITLE} · {date}", f"共 {len(df)} 只", ""]

    has_name = "name" in df.columns
    for i, row in enumerate(df.itertuples(index=False), 1):
        name = getattr(row, "name", "—") if has_name else "—"
        name = name if pd.notna(name) else "—"
        industry = getattr(row, "industry", "—")
        industry = industry if pd.notna(industry) else "—"
        lines.append(f"{i}. {name} {row.code}｜{industry}")
        close = getattr(row, "close", None)
        if close is not None and pd.notna(close):
            lines.append(
                f"   {close:.2f}  {row.pct_change:+.2f}%  "
                f"{row.amount_yi:.1f}亿  评分 {row.score:.3f}"
            )
        else:
            lines.append(f"   评分 {row.score:.3f}（该日行情缺失）")

    lines.append("")
    lines.append(timing_line(timing))
    if snapshot:
        lines.append("⏱ 盘中快照：收盘前指标仍会变化，以收盘数据为准")
    lines.append(f"{source_note} ｜ {DISCLAIMER}")
    return "\n".join(lines)
