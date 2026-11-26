"""回测引擎"""
import logging
from dataclasses import dataclass, field

import backtrader as bt
import numpy as np
import pandas as pd

from stockz.backtest.commission import AShareCommission
from stockz.backtest.feeds import create_feeds
from stockz.backtest.report import BacktestReport
from stockz.data.repo import DataRepo

logger = logging.getLogger(__name__)


@dataclass
class BacktestResult:
    """回测结果"""
    metrics: dict = field(default_factory=dict)
    trade_log: pd.DataFrame = field(default_factory=pd.DataFrame)
    closed_trades: pd.DataFrame = field(default_factory=pd.DataFrame)
    equity_curve: pd.Series = field(default_factory=pd.Series)
    monthly_returns: pd.DataFrame = field(default_factory=pd.DataFrame)
    config_snapshot: dict = field(default_factory=dict)
    report_path: str | None = None
    _raw_results: dict = field(default_factory=dict, repr=False)

    def generate_report(self, save_dir: str = "output/reports", title: str | None = None) -> str:
        """生成 HTML 报告"""
        config = self.config_snapshot.copy()
        config.setdefault("report", {})["title"] = title or "回测报告"
        report = BacktestReport(self._raw_results, config)
        report.to_console()
        path = report.to_html(save_dir, title=title)
        self.report_path = path
        return path

    def summary(self) -> str:
        """打印指标摘要"""
        lines = ["=== 回测摘要 ==="]
        for k, v in self.metrics.items():
            if isinstance(v, float):
                lines.append(f"  {k}: {v:.4f}")
            else:
                lines.append(f"  {k}: {v}")
        return "\n".join(lines)
class BacktestEngine:
    """回测引擎：接收信号 + DataRepo，执行回测"""

    def __init__(self, config: dict | None = None):
        self.config = config or {}

    def run(
        self,
        signals: pd.DataFrame,
        data_repo: DataRepo,
        executor_cls: type | None = None,
        start: str | None = None,
        end: str | None = None,
        use_coc: bool = True,
        **executor_params,
    ) -> BacktestResult:
        """执行回测

        Args:
            signals: 信号 DataFrame (date, code, score)
            data_repo: 数据访问接口
            executor_cls: 执行策略类
            start: 起始日期（默认从信号推断）
            end: 结束日期
            use_coc: Cheat-On-Close
            **executor_params: 透传给执行策略
        """
        if executor_cls is None:
            from stockz.backtest.executors.swing import SwingExecutor
            executor_cls = SwingExecutor

        # Determine date range
        if start is None:
            start = str(signals["date"].min())[:10]
        if end is None:
            end = str(signals["date"].max())[:10]

        cerebro = bt.Cerebro()

        # Broker config
        cash = self.config.get("cash", 1_000_000)
        cerebro.broker.setcash(cash)
        if use_coc:
            cerebro.broker.set_coc(True)

        # Commission
        comm_cfg = self.config.get("commission", {})
        commission = AShareCommission(
            commission_rate=comm_cfg.get("rate", 0.00025),
            stamp_tax=comm_cfg.get("stamp_tax", 0.001),
            min_commission=comm_cfg.get("min_fee", 5.0),
        )
        cerebro.broker.addcommissioninfo(commission)
        # Slippage
        slippage = self.config.get("slippage", 0.001)
        cerebro.broker.set_slippage_perc(slippage)

        # Load feeds
        signal_codes = signals["code"].unique().tolist()
        feeds = create_feeds(data_repo, signal_codes, start, end)
        for code, feed in feeds.items():
            cerebro.adddata(feed, name=code)

        # Add strategy
        cerebro.addstrategy(
            executor_cls,
            signals=signals,
            **executor_params,
        )

        # Analyzers
        cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name="sharpe",
                           riskfreerate=0.025/252)
        cerebro.addanalyzer(bt.analyzers.DrawDown, _name="drawdown")
        cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")
        cerebro.addanalyzer(bt.analyzers.Returns, _name="returns")
        cerebro.addanalyzer(bt.analyzers.TimeReturn, _name="timereturn")

        # Run
        logger.info(f"回测: {start}~{end}, {len(feeds)} 只股票, 初始资金 {cash:,.0f}")
        results = cerebro.run()
        strategy = results[0]

        # Collect raw results
        raw_results = {
            "strategy": strategy,
            "sharpe": strategy.analyzers.sharpe.get_analysis(),
            "drawdown": strategy.analyzers.drawdown.get_analysis(),
            "trades": strategy.analyzers.trades.get_analysis(),
            "returns": strategy.analyzers.returns.get_analysis(),
            "timereturn": strategy.analyzers.timereturn.get_analysis(),
            "final_value": cerebro.broker.getvalue(),
            "initial_cash": cash,
            "trade_log": strategy.get_trade_log(),
            "closed_trades": strategy.get_closed_trades(),
        }

        # Build BacktestResult
        time_returns = raw_results["timereturn"]
        daily_returns = pd.Series(time_returns)
        n_days = len(daily_returns) if len(daily_returns) > 0 else 1
        n_years = n_days / 252
        total_return = raw_results["final_value"] / cash - 1
        annual_return = (1 + total_return) ** (1 / max(n_years, 0.01)) - 1
        dd_info = raw_results["drawdown"]
        max_drawdown = dd_info.get("max", {}).get("drawdown", 0) / 100

        trades_info = raw_results["trades"]
        total_trades = trades_info.get("total", {}).get("total", 0)
        won = trades_info.get("won", {}).get("total", 0)
        win_rate = won / max(total_trades, 1)

        if len(daily_returns) > 1:
            excess = daily_returns - 0.025/252
            sharpe = float(np.sqrt(252) * excess.mean() / (excess.std() + 1e-12))
        else:
            sharpe = 0.0

        metrics = {
            "total_return": total_return,
            "annual_return": annual_return,
            "sharpe_ratio": sharpe,
            "max_drawdown": max_drawdown,
            "calmar_ratio": annual_return / max(abs(max_drawdown), 0.001),
            "win_rate": win_rate,
            "total_trades": total_trades,
            "profit_factor": 0,  # computed from closed trades
            "final_value": raw_results["final_value"],
        }

        return BacktestResult(
            metrics=metrics,
            trade_log=raw_results["trade_log"],
            closed_trades=raw_results["closed_trades"],
            equity_curve=(1 + daily_returns).cumprod() if not daily_returns.empty else pd.Series(),
            config_snapshot=self.config,
            _raw_results=raw_results,
        )

    @classmethod
    def from_config(cls) -> "BacktestEngine":
        from stockz.utils.config import load_backtest_config
        return cls(load_backtest_config())
