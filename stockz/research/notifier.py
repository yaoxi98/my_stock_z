"""通知渠道"""

import base64
import hashlib
import hmac
import logging
import time
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import ClassVar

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


class FeishuError(RuntimeError):
    """飞书接口返回非成功状态"""


class FeishuNotifier(Notifier):
    """飞书群自定义机器人 Webhook 通知

    - 支持「加签」安全设置（secret），未配置签名时按关键词/IP 白名单校验
    - 校验响应体：飞书失败时 HTTP 仍是 200，只看状态码会把失败当成功（静默丢消息）
    """

    _OK_CODES: ClassVar[set] = {0, None}

    def __init__(self, webhook_url: str, secret: str | None = None, timeout: float = 10):
        self._webhook_url = webhook_url
        self._secret = secret
        self._timeout = timeout

    def _sign_params(self) -> dict:
        """飞书加签：base64(HMAC-SHA256(key="timestamp\\nsecret", msg=""))"""
        if not self._secret:
            return {}
        ts = str(int(time.time()))
        string_to_sign = f"{ts}\n{self._secret}"
        digest = hmac.new(string_to_sign.encode("utf-8"), b"", digestmod=hashlib.sha256).digest()
        return {"timestamp": ts, "sign": base64.b64encode(digest).decode("utf-8")}

    def send_text(self, text: str) -> None:
        """发送纯文本；失败抛 FeishuError"""
        import requests

        payload = {"msg_type": "text", "content": {"text": text}}
        payload.update(self._sign_params())

        try:
            resp = requests.post(self._webhook_url, json=payload, timeout=self._timeout)
        except Exception as e:
            raise FeishuError(f"请求飞书失败: {e}") from e

        if not resp.ok:
            raise FeishuError(f"飞书 HTTP {resp.status_code}: {resp.text[:200]}")

        try:
            data = resp.json()
        except ValueError:
            raise FeishuError(f"飞书返回非 JSON: {resp.text[:200]}") from None

        code = data.get("code", data.get("StatusCode"))
        if code not in self._OK_CODES:
            msg = data.get("msg") or data.get("StatusMessage") or data
            raise FeishuError(f"飞书拒绝消息 code={code}: {msg}")

        logger.info(f"[FeishuNotifier] 发送成功（{len(text)} 字）")

    def send(self, signals: pd.DataFrame, title: str = "") -> None:
        if signals.empty:
            logger.warning("[FeishuNotifier] 信号为空，跳过发送")
            return
        text_lines = [f"{title or '选股信号'}（{len(signals)} 只）", ""]
        for i, (_, row) in enumerate(signals.head(10).iterrows(), 1):
            extra = ""
            if "name" in row and pd.notna(row["name"]):
                extra = f" {row['name']}"
            text_lines.append(f"{i}. {row['code']}{extra}  得分 {row.get('score', 0):.4f}")
        if len(signals) > 10:
            text_lines.append(f"… 共 {len(signals)} 只")
        self.send_text("\n".join(text_lines))
