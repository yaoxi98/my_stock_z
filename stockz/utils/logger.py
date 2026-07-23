"""统一日志配置"""
import logging
import os
from pathlib import Path


_initialized = False


def setup_logging(level: str = None, log_file: str = None) -> None:
    """初始化日志配置

    Args:
        level: 日志级别 (DEBUG/INFO/WARNING/ERROR)，默认从 settings.yaml 读取
        log_file: 日志文件路径，默认从 settings.yaml 读取
    """
    global _initialized
    if _initialized:
        return

    if level is None or log_file is None:
        try:
            from stockz.utils.config import load_config, get_project_root
            settings = load_config("settings")
            log_cfg = settings.get("logging", {})
            level = level or log_cfg.get("level", "INFO")
            if log_file is None:
                log_file = log_cfg.get("file")
                if log_file:
                    log_file = str(get_project_root() / log_file)
        except Exception:
            level = level or "INFO"

    log_level = getattr(logging, level.upper(), logging.INFO)

    handlers = [logging.StreamHandler()]
    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))

    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
        force=True,
    )
    _initialized = True


def get_logger(name: str) -> logging.Logger:
    """获取命名 logger"""
    setup_logging()
    return logging.getLogger(name)
