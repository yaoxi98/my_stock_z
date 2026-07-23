"""通知渠道"""
import json
import logging
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)


class Notifier(ABC):
    @abstractmethod
    def send(self, signals: pd.DataFrame, title: str = "") -> None:
        pass


class FileNotifier(Notifier):
    """文件日志通知"""

    def __init__(self, output_dir: str = "output/signals"):
        self._output_dir = Path(output_dir)
        self._output_dir.mkdir(parents=True, exist_ok=True)

    def send(self, signals: pd.DataFrame, title: str = "") -> None:
        date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self._output_dir / f"signals_{date_str}.csv"
        signals.to_csv(path, index=False)
        logger.info(f"[FileNotifier] 信号已保存: {path} ({len(signals)} 条)")


class FeishuNotifier(Notifier):
    """飞书 Webhook 通知"""

    def __init__(self, webhook_url: str):
        self._webhook_url = webhook_url

    def send(self, signals: pd.DataFrame, title: str = "") -> None:
        if signals.empty:
            return
        try:
            import requests
            text_lines = [f"**{title or '选股信号'}** ({len(signals)} 只)\n"]
            for _, row in signals.head(10).iterrows():
                text_lines.append(f"- {row['code']}  得分: {row.get('score', 0):.4f}")
            if len(signals) > 10:
                text_lines.append(f"... 共 {len(signals)} 只")

            payload = {
                "msg_type": "text",
                "content": {"text": "\n".join(text_lines)},
            }
            resp = requests.post(self._webhook_url, json=payload, timeout=10)
            logger.info(f"[FeishuNotifier] 发送完成: {resp.status_code}")
        except Exception as e:
            logger.error(f"[FeishuNotifier] 发送失败: {e}")
