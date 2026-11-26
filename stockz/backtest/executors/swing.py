"""知行短线波段执行器"""
import logging

from stockz.backtest.executors.base import BaseSwingExecutor
from stockz.backtest.filters import is_limit_up

logger = logging.getLogger(__name__)


class SwingExecutor(BaseSwingExecutor):
    """短线波段：止损 + 超时 + 涨停顺延"""

    params = (
        ("stop_loss_pct", 2.5),
        ("intraday_stop_loss", True),
        # 第 timeout_days 个交易日强制离场
        ("timeout_days", 4),
        # True: 第 timeout_days-1 天收盘不高于买入价就先离场（"第3天未涨"）
        ("day3_not_up_exit", True),
    )

    def _build_position_info(self, data, price, current_date) -> dict:
        info = super()._build_position_info(data, price, current_date)
        info["pending_sell"] = None
        return info

    def notify_trade(self, trade):
        if trade.justopened:
            self._open_sizes[trade.ref] = trade.size
            code = self._get_code(trade.data)
            if code in self._positions:
                self._positions[code]["buy_price"] = trade.price
            return
        super().notify_trade(trade)

    def next(self):
        current_date = self.datas[0].datetime.date(0)
        date_str = current_date.strftime("%Y-%m-%d")
        self._refresh_code_map()

        codes_to_sell = []
        for code, pos_info in list(self._positions.items()):
            data = pos_info["data"]
            if len(data) == 0:
                continue
            pos_info["hold_days"] += 1
            hold_days = pos_info["hold_days"]
            close = data.close[0]
            low = data.low[0]
            buy_price = pos_info["buy_price"]
            pending = pos_info.get("pending_sell")

            pnl_pct = (close / buy_price - 1) * 100
            intraday_loss_pct = (low / buy_price - 1) * 100

            sell_reason = None
            if pending:
                sell_reason = pending
            if sell_reason is None:
                if self.p.intraday_stop_loss:
                    if intraday_loss_pct <= -self.p.stop_loss_pct:
                        sell_reason = "stop_loss"
                elif pnl_pct <= -self.p.stop_loss_pct:
                    sell_reason = "stop_loss"
            if sell_reason is None and self.p.timeout_days > 0:
                early_exit_day = self.p.timeout_days - 1
                if self.p.day3_not_up_exit and hold_days == early_exit_day:
                    if close <= buy_price:
                        sell_reason = f"timeout_day{early_exit_day}"
                elif hold_days >= self.p.timeout_days:
                    sell_reason = f"timeout_day{self.p.timeout_days}"
            if sell_reason:
                codes_to_sell.append((code, sell_reason))

        for code, reason in codes_to_sell:
            pos_info = self._positions.get(code)
            if pos_info is None:
                continue
            data = pos_info["data"]
            pct_change = self._get_pct_change(data)
            if reason != "stop_loss" and is_limit_up(code, pct_change):
                self._positions[code]["pending_sell"] = reason
                continue
            sold = self._do_sell(code, reason, date_str)
            if not sold and code in self._positions:
                self._positions[code]["pending_sell"] = reason

        candidates = self._find_candidates(date_str)
        self._execute_buy(candidates, date_str, current_date)
