"""
回测报告生成

指标:
- 总收益率 / 年化收益率
- Sharpe Ratio (年化, rf=2.5%)
- 最大回撤 / 回撤天数
- Calmar Ratio
- 胜率 / 盈亏比
- 月度收益矩阵
- 换手率 / 交易次数 / 佣金总额
- vs 沪深300 基准

输出: 控制台摘要 + HTML 报告
"""

import json
import logging
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# 统一卖出原因标签：覆盖所有内置策略（多因子 + 知行砖形图）
# 可通过 config["report"]["reason_labels"] 追加或覆盖
_DEFAULT_REASON_LABELS: dict[str, str] = {
    # 多因子波段策略
    "stop_loss":      "止损",
    "trailing_stop":  "止盈回撤",
    "timeout":        "超时",
    # 知行砖形图策略
    "timeout_day3":   "第3天未涨",
    "timeout_day4":   "第4天强平",
    # 跌停延迟卖出（以上原因加后缀）
    "stop_loss(delayed)":      "止损(延迟)",
    "timeout_day3(delayed)":   "第3天未涨(延迟)",
    "timeout_day4(delayed)":   "第4天强平(延迟)",
    "trailing_stop(delayed)":  "止盈回撤(延迟)",
    "timeout(delayed)":        "超时(延迟)",
    # 高开跳空退出
    "gap_bail":                "高开跳空退出",
}


class BacktestReport:
    """回测报告生成器（多策略通用）"""

    def __init__(self, results: dict, config: dict):
        self.results = results
        self.config = config
        report_cfg = config.get("report", {})
        self.rf = report_cfg.get("risk_free_rate", 0.025)
        # 策略标题：优先 config["report"]["title"]，默认多因子
        self.title = report_cfg.get("title", "多因子选股策略")
        # 合并用户自定义原因标签（config["report"]["reason_labels"]）
        extra = report_cfg.get("reason_labels", {})
        self._reason_labels: dict[str, str] = {**_DEFAULT_REASON_LABELS, **extra}
        # 股票中文名称映射 {code: name}，由调用方通过 results["code_names"] 传入
        self._code_names: dict[str, str] = results.get("code_names", {})

    def summary(self) -> dict:
        """计算核心指标"""
        initial = self.results["initial_cash"]
        final = self.results["final_value"]
        total_return = (final / initial - 1)

        # 日收益率序列
        time_returns = self.results.get("timereturn", {})
        daily_returns = pd.Series(time_returns)

        # 交易天数
        n_days = len(daily_returns) if len(daily_returns) > 0 else 1
        n_years = n_days / 252

        # 年化收益
        annual_return = (1 + total_return) ** (1 / max(n_years, 0.01)) - 1

        # Sharpe
        if len(daily_returns) > 1:
            excess = daily_returns - self.rf / 252
            sharpe = np.sqrt(252) * excess.mean() / (excess.std() + 1e-12)
        else:
            sharpe = 0

        # 最大回撤
        dd_info = self.results.get("drawdown", {})
        max_drawdown = dd_info.get("max", {}).get("drawdown", 0) / 100
        max_dd_len = dd_info.get("max", {}).get("len", 0)

        # Calmar
        calmar = annual_return / max(abs(max_drawdown), 0.001) if max_drawdown != 0 else 0

        # Sortino
        if len(daily_returns) > 1:
            downside = daily_returns[daily_returns < 0]
            downside_std = downside.std() if len(downside) > 0 else 1e-12
            sortino = np.sqrt(252) * (daily_returns.mean() - self.rf / 252) / (downside_std + 1e-12)
        else:
            sortino = 0

        # 交易统计
        trades = self.results.get("trades", {})
        total_trades = trades.get("total", {}).get("total", 0)
        won = trades.get("won", {}).get("total", 0)
        lost = trades.get("lost", {}).get("total", 0)
        win_rate = won / max(total_trades, 1)

        # 盈亏比
        avg_win = trades.get("won", {}).get("pnl", {}).get("average", 0)
        avg_loss = abs(trades.get("lost", {}).get("pnl", {}).get("average", 1))
        profit_loss_ratio = avg_win / max(avg_loss, 1e-8)

        return {
            "initial_cash": initial,
            "final_value": final,
            "total_return": total_return,
            "annual_return": annual_return,
            "sharpe_ratio": sharpe,
            "sortino_ratio": sortino,
            "max_drawdown": max_drawdown,
            "max_drawdown_days": max_dd_len,
            "calmar_ratio": calmar,
            "total_trades": total_trades,
            "n_won": won,
            "n_lost": lost,
            "win_rate": win_rate,
            "profit_loss_ratio": profit_loss_ratio,
            "n_trading_days": n_days,
        }

    def monthly_returns(self) -> pd.DataFrame:
        """月度收益矩阵 (年×月)"""
        time_returns = self.results.get("timereturn", {})
        if not time_returns:
            return pd.DataFrame()

        daily = pd.Series(time_returns)
        daily.index = pd.to_datetime(daily.index)

        # 计算月度收益
        monthly = (1 + daily).resample("ME").prod() - 1
        monthly_df = pd.DataFrame({
            "year": monthly.index.year,
            "month": monthly.index.month,
            "return": monthly.values,
        })

        pivot = monthly_df.pivot(index="year", columns="month", values="return")
        pivot.columns = [f"{m}月" for m in pivot.columns]

        # 添加年度总收益
        yearly = (1 + daily).resample("YE").prod() - 1
        pivot["全年"] = yearly.values[:len(pivot)]

        return pivot

    def equity_curve(self) -> pd.Series:
        """净值曲线"""
        time_returns = self.results.get("timereturn", {})
        if not time_returns:
            return pd.Series()

        daily = pd.Series(time_returns)
        daily.index = pd.to_datetime(daily.index)
        equity = (1 + daily).cumprod()
        return equity

    def drawdown_series(self) -> pd.Series:
        """回撤序列"""
        equity = self.equity_curve()
        if equity.empty:
            return pd.Series()
        peak = equity.expanding().max()
        dd = (equity - peak) / peak
        return dd

    def sell_reason_stats(self) -> dict:
        """统计卖出原因分布"""
        trade_log = self.results.get("trade_log", pd.DataFrame())
        if trade_log.empty or "reason" not in trade_log.columns:
            return {}

        sells = trade_log[trade_log["action"] == "sell"]
        if sells.empty:
            return {}

        counts = sells["reason"].value_counts().to_dict()
        total = len(sells)
        stats = {}
        for reason, count in counts.items():
            stats[reason] = {"count": count, "pct": count / total}
        return stats
    def to_console(self):
        """打印控制台摘要"""
        s = self.summary()

        print("\n" + "=" * 60)
        print(f"回测报告  [{self.title}]")
        print("=" * 60)

        print("\n--- 收益指标 ---")
        print(f"  初始资金:     {s['initial_cash']:>15,.2f}")
        print(f"  最终净值:     {s['final_value']:>15,.2f}")
        print(f"  总收益率:     {s['total_return']:>14.2%}")
        print(f"  年化收益率:   {s['annual_return']:>14.2%}")

        print("\n--- 风险指标 ---")
        print(f"  Sharpe Ratio: {s['sharpe_ratio']:>14.4f}")
        print(f"  Sortino Ratio:{s['sortino_ratio']:>14.4f}")
        print(f"  最大回撤:     {s['max_drawdown']:>14.2%}")
        print(f"  最大回撤天数: {int(s['max_drawdown_days']):>14d}")
        print(f"  Calmar Ratio: {s['calmar_ratio']:>14.4f}")

        print("\n--- 交易统计 ---")
        print(f"  总交易次数:   {s['total_trades']:>14d}")
        print(f"  胜率:         {s['win_rate']:>14.2%}")
        print(f"  盈亏比:       {s['profit_loss_ratio']:>14.4f}")
        print(f"  交易天数:     {s['n_trading_days']:>14d}")

        # 卖出原因统计
        reason_stats = self.sell_reason_stats()
        if reason_stats:
            print("\n--- 卖出原因 ---")
            for reason, info in reason_stats.items():
                label = self._reason_labels.get(reason, reason)
                print(f"  {label}:  {info['count']:>6d} 笔  ({info['pct']:>6.1%})")

        # 月度收益
        monthly = self.monthly_returns()
        if not monthly.empty:
            print("\n--- 月度收益 ---")
            print(monthly.to_string(float_format=lambda x: f"{x:.2%}" if pd.notna(x) else ""))

        print("=" * 60)
    def to_html(self, output_dir: str, title: str | None = None, filename: str | None = None):
        """生成 HTML 报告

        Args:
            output_dir: 输出目录
            title:      报告标题，默认使用 config["report"]["title"] 或 "多因子选股策略"
            filename:   HTML 文件名，默认 backtest_report.html
        """
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        report_title = title or self.title

        s = self.summary()
        equity = self.equity_curve()
        dd = self.drawdown_series()
        monthly = self.monthly_returns()
        reason_stats = self.sell_reason_stats()

        # 净值数据 (JSON)
        equity_data = "[]"
        if not equity.empty:
            equity_data = json.dumps([
                {"x": d.strftime("%Y-%m-%d"), "y": round(v, 4)}
                for d, v in equity.items()
            ])

        dd_data = "[]"
        if not dd.empty:
            dd_data = json.dumps([
                {"x": d.strftime("%Y-%m-%d"), "y": round(v * 100, 2)}
                for d, v in dd.items()
            ])

        # 月度收益表
        monthly_html = ""
        if not monthly.empty:
            monthly_html = monthly.to_html(
                float_format=lambda x: f"{x:.2%}" if pd.notna(x) else "",
                classes="table table-sm table-bordered",
            )

        # 交易明细表 (每笔下单)
        trade_log_html = self._build_trade_log_html()

        # 完整交易表 (买卖配对)
        closed_trades_html = self._build_closed_trades_html()

        # 卖出原因统计 HTML（使用统一标签）
        if reason_stats:
            reason_items = ""
            for reason, info in reason_stats.items():
                label = self._reason_labels.get(reason, reason)
                reason_items += (
                    f'<div class="metric">'
                    f'<div class="value">{info["count"]}</div>'
                    f'<div class="label">{label} ({info["pct"]:.1%})</div>'
                    f'</div>\n'
                )
            reason_html = f"""
    <div class="card">
        <h2>卖出原因分布</h2>
        <div class="metrics">
            {reason_items}
        </div>
    </div>"""
        else:
            reason_html = ""
        html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <title>{report_title} - 回测报告</title>
    <style>
        body {{ font-family: -apple-system, 'Microsoft YaHei', sans-serif; margin: 20px; background: #f5f5f5; }}
        .container {{ max-width: 1200px; margin: 0 auto; }}
        .card {{ background: white; border-radius: 8px; padding: 20px; margin-bottom: 20px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
        h1 {{ color: #333; border-bottom: 2px solid #e74c3c; padding-bottom: 10px; }}
        h2 {{ color: #555; }}
        .metrics {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 15px; }}
        .metric {{ background: #f8f9fa; padding: 15px; border-radius: 6px; text-align: center; }}
        .metric .value {{ font-size: 24px; font-weight: bold; color: #2c3e50; }}
        .metric .label {{ font-size: 12px; color: #888; margin-top: 5px; }}
        .positive {{ color: #e74c3c; }}
        .negative {{ color: #27ae60; }}
        table {{ width: 100%; border-collapse: collapse; }}
        th, td {{ padding: 6px 10px; border: 1px solid #ddd; text-align: right; font-size: 13px; }}
        th {{ background: #f8f9fa; position: sticky; top: 0; z-index: 1; }}
        canvas {{ width: 100%; height: 300px; }}
        .chart-container {{ position: relative; height: 300px; }}
        .trade-table-wrap {{ max-height: 600px; overflow-y: auto; }}
        .buy-row {{ background: #fff5f5; }}
        .sell-row {{ background: #f5fff5; }}
        .pnl-positive {{ color: #e74c3c; font-weight: bold; }}
        .pnl-negative {{ color: #27ae60; font-weight: bold; }}
        .table-summary {{ font-size: 13px; color: #666; margin-top: 8px; }}
        .search-box {{ margin-bottom: 10px; }}
        .search-box input {{ padding: 6px 12px; border: 1px solid #ddd; border-radius: 4px; width: 200px; font-size: 13px; }}
    </style>
    <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.js"></script>
</head>
<body>
<div class="container">
    <h1>{report_title} — 回测报告</h1>

    <div class="card">
        <h2>核心指标</h2>
        <div class="metrics">
            <div class="metric">
                <div class="value {'positive' if s['total_return'] > 0 else 'negative'}">{s['total_return']:.2%}</div>
                <div class="label">总收益率</div>
            </div>
            <div class="metric">
                <div class="value">{s['annual_return']:.2%}</div>
                <div class="label">年化收益率</div>
            </div>
            <div class="metric">
                <div class="value">{s['sharpe_ratio']:.2f}</div>
                <div class="label">Sharpe Ratio</div>
            </div>
            <div class="metric">
                <div class="value negative">{s['max_drawdown']:.2%}</div>
                <div class="label">最大回撤</div>
            </div>
            <div class="metric">
                <div class="value">{s['calmar_ratio']:.2f}</div>
                <div class="label">Calmar Ratio</div>
            </div>
            <div class="metric">
                <div class="value">{s['win_rate']:.1%}</div>
                <div class="label">胜率</div>
            </div>
            <div class="metric">
                <div class="value">{s['total_trades']}</div>
                <div class="label">总交易次数</div>
            </div>
            <div class="metric">
                <div class="value">{s['final_value']:,.0f}</div>
                <div class="label">最终净值</div>
            </div>
        </div>
    </div>

    {reason_html}

    <div class="card">
        <h2>净值曲线</h2>
        <div class="chart-container">
            <canvas id="equityChart"></canvas>
        </div>
    </div>

    <div class="card">
        <h2>回撤曲线</h2>
        <div class="chart-container">
            <canvas id="drawdownChart"></canvas>
        </div>
    </div>

    <div class="card">
        <h2>月度收益</h2>
        {monthly_html}
    </div>

    <div class="card">
        <h2>完整交易 (买卖配对)</h2>
        <div class="search-box">
            <input type="text" id="searchClosed" placeholder="搜索代码或名称..." onkeyup="filterTable('searchClosed','closedTable')">
        </div>
        <div class="trade-table-wrap">
            {closed_trades_html}
        </div>
    </div>

    <div class="card">
        <h2>交易明细 (逐笔下单)</h2>
        <div class="search-box">
            <input type="text" id="searchLog" placeholder="搜索代码或名称..." onkeyup="filterTable('searchLog','logTable')">
        </div>
        <div class="trade-table-wrap">
            {trade_log_html}
        </div>
    </div>
    <div class="card" style="font-size:12px; color:#888;">
        <p>生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
        <p>初始资金: {s['initial_cash']:,.0f} | 交易天数: {s['n_trading_days']} | 无风险利率: {self.rf:.1%}</p>
    </div>
</div>

<script>
const equityData = {equity_data or '[]'};
const drawdownData = {dd_data or '[]'};

if (equityData.length > 0) {{
    new Chart(document.getElementById('equityChart'), {{
        type: 'line',
        data: {{
            labels: equityData.map(d => d.x),
            datasets: [{{
                label: '累计净值',
                data: equityData.map(d => d.y),
                borderColor: '#e74c3c',
                backgroundColor: 'rgba(231,76,60,0.1)',
                fill: true,
                pointRadius: 0,
                borderWidth: 1.5,
            }}]
        }},
        options: {{
            responsive: true,
            maintainAspectRatio: false,
            scales: {{ x: {{ display: true, ticks: {{ maxTicksLimit: 10 }} }} }},
            plugins: {{ legend: {{ display: false }} }},
        }}
    }});
}}

if (drawdownData.length > 0) {{
    new Chart(document.getElementById('drawdownChart'), {{
        type: 'line',
        data: {{
            labels: drawdownData.map(d => d.x),
            datasets: [{{
                label: '回撤 (%)',
                data: drawdownData.map(d => d.y),
                borderColor: '#27ae60',
                backgroundColor: 'rgba(39,174,96,0.1)',
                fill: true,
                pointRadius: 0,
                borderWidth: 1.5,
            }}]
        }},
        options: {{
            responsive: true,
            maintainAspectRatio: false,
            scales: {{ x: {{ display: true, ticks: {{ maxTicksLimit: 10 }} }} }},
            plugins: {{ legend: {{ display: false }} }},
        }}
    }});
}}
function filterTable(inputId, tableId) {{
    const q = document.getElementById(inputId).value.toUpperCase();
    const rows = document.getElementById(tableId).querySelectorAll('tbody tr');
    rows.forEach(row => {{
        const code = row.cells[0] ? row.cells[0].textContent.toUpperCase() : '';
        const name = row.cells[1] ? row.cells[1].textContent.toUpperCase() : '';
        row.style.display = (code.includes(q) || name.includes(q)) ? '' : 'none';
    }});
}}
</script>
</body>
</html>"""

        output_path = output_dir / (filename or "backtest_report.html")
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html)

        logger.info(f"HTML 报告已生成: {output_path}")
        return str(output_path)
    def _build_trade_log_html(self) -> str:
        """构建逐笔下单明细 HTML 表格"""
        trade_log = self.results.get("trade_log", pd.DataFrame())
        if trade_log.empty:
            return "<p>无交易记录</p>"

        rows = []
        for _, r in trade_log.iterrows():
            action = r.get("action", "")
            css = "buy-row" if action == "buy" else "sell-row"
            action_text = "买入" if action == "buy" else "卖出"
            size = r.get("size", 0)
            price = r.get("price", 0)
            amount = abs(size * price)

            raw_reason = r.get("reason", "")
            reason_text = self._reason_labels.get(raw_reason, raw_reason) if pd.notna(raw_reason) else ""

            vol_str = f'{r["volume"]:,.0f}' if pd.notna(r.get("volume")) else "-"
            open_str = f'{r["open"]:.2f}' if pd.notna(r.get("open")) else "-"
            high_str = f'{r["high"]:.2f}' if pd.notna(r.get("high")) else "-"
            low_str = f'{r["low"]:.2f}' if pd.notna(r.get("low")) else "-"

            code = r.get("code", "")
            name = self._code_names.get(code, "")

            rows.append(
                f'<tr class="{css}">'
                f'<td style="text-align:left">{code}</td>'
                f'<td style="text-align:left">{name}</td>'
                f'<td>{r.get("date","")}</td>'
                f'<td>{action_text}</td>'
                f'<td>{reason_text}</td>'
                f'<td>{abs(size):,}</td>'
                f'<td>{price:.2f}</td>'
                f'<td>{amount:,.0f}</td>'
                f'<td>{open_str}</td>'
                f'<td>{high_str}</td>'
                f'<td>{low_str}</td>'
                f'<td>{vol_str}</td>'
                f'</tr>'
            )

        body = "\n".join(rows)
        return f"""<table id="logTable">
<thead><tr>
    <th style="text-align:left">股票代码</th><th style="text-align:left">名称</th><th>交易日期</th><th>方向</th><th>原因</th>
    <th>数量(股)</th><th>成交价</th><th>成交额</th>
    <th>开盘</th><th>最高</th><th>最低</th><th>成交量</th>
</tr></thead>
<tbody>{body}</tbody>
</table>
<div class="table-summary">共 {len(trade_log)} 笔下单</div>"""
    def _build_closed_trades_html(self) -> str:
        """构建买卖配对 HTML 表格 (含盈亏)"""
        closed = self.results.get("closed_trades", pd.DataFrame())
        if closed.empty:
            return "<p>无已平仓交易</p>"

        total_pnl = closed["pnl_net"].sum() if "pnl_net" in closed.columns else 0
        total_commission = closed["commission"].sum() if "commission" in closed.columns else 0
        win_count = (closed["pnl_net"] > 0).sum() if "pnl_net" in closed.columns else 0

        rows = []
        for _, r in closed.iterrows():
            pnl = r.get("pnl_net", 0)
            pnl_css = "pnl-positive" if pnl > 0 else "pnl-negative" if pnl < 0 else ""
            ret = (r.get("sell_price", 0) / r.get("buy_price", 1) - 1) * 100 if r.get("buy_price", 0) > 0 else 0
            ret_css = "pnl-positive" if ret > 0 else "pnl-negative" if ret < 0 else ""

            raw_reason = r.get("sell_reason", "")
            reason_text = self._reason_labels.get(raw_reason, raw_reason) if pd.notna(raw_reason) else ""

            code = r.get("code", "")
            name = self._code_names.get(code, "")

            rows.append(
                f'<tr>'
                f'<td style="text-align:left">{code}</td>'
                f'<td style="text-align:left">{name}</td>'
                f'<td>{r.get("buy_date","")}</td>'
                f'<td>{r.get("buy_price",0):.2f}</td>'
                f'<td>{r.get("size",0):,}</td>'
                f'<td>{r.get("sell_date","")}</td>'
                f'<td>{r.get("sell_price",0):.2f}</td>'
                f'<td>{reason_text}</td>'
                f'<td class="{ret_css}">{ret:+.2f}%</td>'
                f'<td class="{pnl_css}">{pnl:+,.0f}</td>'
                f'<td>{r.get("commission",0):,.0f}</td>'
                f'</tr>'
            )

        body = "\n".join(rows)
        pnl_css = "pnl-positive" if total_pnl > 0 else "pnl-negative"
        return f"""<table id="closedTable">
<thead><tr>
    <th style="text-align:left">股票代码</th><th style="text-align:left">名称</th><th>买入日期</th><th>买入价</th>
    <th>数量(股)</th><th>卖出日期</th><th>卖出价</th>
    <th>卖出原因</th><th>收益率</th><th>净盈亏</th><th>手续费</th>
</tr></thead>
<tbody>{body}</tbody>
</table>
<div class="table-summary">
    共 {len(closed)} 笔完整交易 |
    盈利 {win_count} 笔 / 亏损 {len(closed) - win_count} 笔 |
    总净盈亏: <span class="{pnl_css}">{total_pnl:+,.0f}</span> |
    总手续费: {total_commission:,.0f}
</div>"""
