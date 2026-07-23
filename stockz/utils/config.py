"""配置加载工具"""
import os
import re
from pathlib import Path
from typing import Any

import yaml


def get_project_root() -> Path:
    """向上查找包含 pyproject.toml 的目录作为项目根"""
    current = Path(__file__).resolve().parent
    for parent in [current] + list(current.parents):
        if (parent / "pyproject.toml").exists():
            return parent
    raise FileNotFoundError("找不到 pyproject.toml，无法确定项目根目录")


def _expand_env_vars(data: Any) -> Any:
    """递归替换字典/列表中的 ${ENV_VAR} 为环境变量值"""
    if isinstance(data, str):
        return os.path.expandvars(data)
    elif isinstance(data, dict):
        return {k: _expand_env_vars(v) for k, v in data.items()}
    elif isinstance(data, list):
        return [_expand_env_vars(item) for item in data]
    return data


def load_config(name: str = "settings") -> dict:
    """加载 config/{name}.yaml，支持 ${ENV_VAR} 替换"""
    config_path = get_project_root() / "config" / f"{name}.yaml"
    if not config_path.exists():
        raise FileNotFoundError(f"配置文件不存在: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return _expand_env_vars(data)


def load_strategy_config(strategy_name: str) -> dict:
    """加载 config/strategy/{strategy_name}.yaml"""
    config_path = get_project_root() / "config" / "strategy" / f"{strategy_name}.yaml"
    if not config_path.exists():
        raise FileNotFoundError(f"策略配置文件不存在: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return _expand_env_vars(data)


def load_backtest_config(name: str = "default") -> dict:
    """加载 config/backtest/{name}.yaml"""
    config_path = get_project_root() / "config" / "backtest" / f"{name}.yaml"
    if not config_path.exists():
        raise FileNotFoundError(f"回测配置文件不存在: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return _expand_env_vars(data)


def get_db_path() -> str:
    """从 settings.yaml 解析数据库绝对路径"""
    settings = load_config("settings")
    db_relative = settings.get("database", {}).get("path", "data/stock.db")
    db_path = get_project_root() / db_relative
    return str(db_path)
