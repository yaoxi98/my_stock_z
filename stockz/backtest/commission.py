"""A股佣金模型"""
import backtrader as bt


class AShareCommission(bt.CommInfoBase):
    params = (
        ("commission_rate", 0.00025),
        ("stamp_tax", 0.001),
        ("min_commission", 5.0),
        ("stocklike", True),
        ("commtype", bt.CommInfoBase.COMM_PERC),
    )

    def _getcommission(self, size, price, pseudoexec):
        turnover = abs(size) * price
        commission = max(turnover * self.p.commission_rate, self.p.min_commission)
        if size < 0:
            commission += turnover * self.p.stamp_tax
        return commission

    def get_margin(self, price):
        return price
