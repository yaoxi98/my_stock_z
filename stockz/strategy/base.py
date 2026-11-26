"""策略基类"""
from abc import ABC, abstractmethod

import pandas as pd

from stockz.data.repo import DataRepo


class BaseScanner(ABC):
    """信号生成器基类"""

    _strategy_name: str = ""

    @abstractmethod
    def scan(self, start: str, end: str, data_repo: DataRepo) -> pd.DataFrame:
        """扫描信号，返回 DataFrame(date, code, score)"""

    @classmethod
    def from_config(cls, config_path: str | None = None) -> "BaseScanner":
        """从配置文件实例化"""
        from stockz.utils.config import load_strategy_config
        config = load_strategy_config(cls._strategy_name)
        return cls(config)
