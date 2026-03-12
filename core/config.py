# -*- coding: utf-8 -*-
import json
import os
from pathlib import Path

from .constants import (
    DEFAULT_COOLDOWN_HOURS,
    DEFAULT_COOLDOWN_OTP_HOURS,
    DEFAULT_DUCKMAIL_API_BASE,
    DEFAULT_OTP_TIMEOUT,
    DEFAULT_STAGGER,
    DEFAULT_WORKERS,
)


DEFAULT_CONFIG = {
    "defaults": {
        "workers": DEFAULT_WORKERS,
        "otp_timeout": DEFAULT_OTP_TIMEOUT,
        "stagger": DEFAULT_STAGGER,
        "cooldown_hours": DEFAULT_COOLDOWN_HOURS,
        "cooldown_otp_hours": DEFAULT_COOLDOWN_OTP_HOURS,
        "limit": 0,
        "console_verbose": False,
        "console_view": "channels",
    },
    "runtime": {
        # 默认使用环境变量代理，减少交互
        "proxy": "auto",
        "duckmail_bearer": "",
        "duckmail_api_base": DEFAULT_DUCKMAIL_API_BASE,
    },
}


def _merge_dict(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_dict(merged[key], val)
        else:
            merged[key] = val
    return merged


def load_config(base_dir: Path) -> tuple:
    config_path = base_dir / "config.json"
    if not config_path.exists():
        return DEFAULT_CONFIG, None, False

    try:
        raw = config_path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("配置不是 JSON 对象")
    except Exception as e:
        print(f"[Warn] 读取配置失败: {e}，将使用默认值")
        return DEFAULT_CONFIG, config_path, False

    # 仅覆盖提供的字段，避免遗漏导致默认值丢失
    return _merge_dict(DEFAULT_CONFIG, data), config_path, True


def get_env_proxy() -> str:
    return (
        os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("ALL_PROXY")
        or os.environ.get("all_proxy")
        or os.environ.get("PROXY")
        or os.environ.get("proxy")
        or ""
    )


def resolve_proxy(runtime_cfg: dict) -> str:
    proxy = str(runtime_cfg.get("proxy", "")).strip()
    if not proxy or proxy.lower() == "auto":
        return get_env_proxy()
    return proxy


def proxy_source(runtime_cfg: dict, resolved_proxy: str) -> str:
    raw = str(runtime_cfg.get("proxy", "")).strip()
    if not resolved_proxy:
        return "未使用"
    if raw and raw.lower() != "auto":
        return "配置文件"
    if raw.lower() == "auto":
        return "环境变量"
    if raw == "":
        return "环境变量"
    return "未知"
