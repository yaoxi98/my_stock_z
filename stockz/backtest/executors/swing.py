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
            if sell_reason is None:
                if hold_days == 3:
                    if close <= buy_price:
                        sell_reason = "timeout_day3"
                elif hold_days >= 4:
                    sell_reason = "timeout_day4"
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
