"""追踪止盈执行器"""
from stockz.backtest.executors.base import BaseSwingExecutor


class TrailingStopExecutor(BaseSwingExecutor):
    """追踪止盈止损"""

    params = (
        ("trail_pct", 0.05),
        ("activate_pct", 0.10),
        ("stop_loss_pct", 0.03),
    )

    def _build_position_info(self, data, price, current_date) -> dict:
        info = super()._build_position_info(data, price, current_date)
        info["max_price"] = price
        info["trailing_active"] = False
        return info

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
            close = data.close[0]
            high = data.high[0]
            buy_price = pos_info["buy_price"]

            # Update max price
            if high > pos_info["max_price"]:
                pos_info["max_price"] = high

            # Check stop loss
            pnl_pct = (close / buy_price - 1)
            if pnl_pct <= -self.p.stop_loss_pct:
                codes_to_sell.append((code, "stop_loss"))
                continue

            # Activate trailing
            if not pos_info["trailing_active"]:
                if pnl_pct >= self.p.activate_pct:
                    pos_info["trailing_active"] = True

            # Check trailing stop
            if pos_info["trailing_active"]:
                drawdown_from_peak = (close / pos_info["max_price"] - 1)
                if drawdown_from_peak <= -self.p.trail_pct:
                    codes_to_sell.append((code, "trailing_stop"))

        for code, reason in codes_to_sell:
            self._do_sell(code, reason, date_str)

        # Buy
        candidates = self._find_candidates(date_str)
        self._execute_buy(candidates, date_str, current_date)
