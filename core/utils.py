# -*- coding: utf-8 -*-
import base64
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import List


def decode_jwt_payload(token: str) -> dict:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return {}
        payload = parts[1]
        padding = 4 - len(payload) % 4
        if padding != 4:
            payload += "=" * padding
        decoded = base64.urlsafe_b64decode(payload)
        return json.loads(decoded)
    except Exception:
        return {}


def build_token_json(email: str, tokens: dict) -> dict:
    access_token = tokens.get("access_token", "")
    refresh_token = tokens.get("refresh_token", "")
    id_token = tokens.get("id_token", "")

    payload = decode_jwt_payload(access_token) if access_token else {}
    auth_info = payload.get("https://api.openai.com/auth", {})
    account_id = auth_info.get("chatgpt_account_id", "")

    exp_timestamp = payload.get("exp")
    expired_str = ""
    if isinstance(exp_timestamp, int) and exp_timestamp > 0:
        exp_dt = datetime.fromtimestamp(exp_timestamp, tz=timezone(timedelta(hours=8)))
        expired_str = exp_dt.strftime("%Y-%m-%dT%H:%M:%S+08:00")

    now = datetime.now(tz=timezone(timedelta(hours=8)))
    return {
        "type": "codex",
        "email": email,
        "expired": expired_str,
        "id_token": id_token,
        "account_id": account_id,
        "access_token": access_token,
        "last_refresh": now.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "refresh_token": refresh_token,
    }


def parse_accounts_file(path: Path) -> List[dict]:
    if not path.exists():
        raise FileNotFoundError(str(path))

    seen = set()
    items = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split("----")
        if len(parts) < 3:
            continue
        email, chatgpt_password, email_pwd = parts[0], parts[1], parts[2]
        oauth_flag = parts[3] if len(parts) >= 4 else ""

        # 兼容旧数据格式：若显式标记 oauth=fail 则跳过，其余视为可用
        if oauth_flag and "oauth=ok" not in oauth_flag:
            if "oauth=fail" in oauth_flag:
                continue
        if email in seen:
            continue
        seen.add(email)
        items.append({
            "email": email,
            "chatgpt_password": chatgpt_password,
            "email_pwd": email_pwd,
        })

    return items
