# -*- coding: utf-8 -*-
import json
import os
from pathlib import Path
from typing import Dict, Iterable, List, Tuple


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _atomic_write_json(path: Path, data: dict) -> None:
    # 使用临时文件原子替换，避免中途崩溃导致状态文件损坏
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp_path.replace(path)


def save_task(task_dir: Path, task_data: dict) -> None:
    ensure_dir(task_dir)
    _atomic_write_json(task_dir / "task.json", task_data)


def load_task(task_dir: Path) -> dict:
    path = task_dir / "task.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_accounts(task_dir: Path, accounts: List[dict]) -> None:
    ensure_dir(task_dir)
    path = task_dir / "accounts.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for item in accounts:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")


def load_accounts(task_dir: Path) -> List[dict]:
    path = task_dir / "accounts.jsonl"
    if not path.exists():
        return []
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        items.append(json.loads(line))
    return items


def save_status(task_dir: Path, status: Dict[str, dict]) -> None:
    ensure_dir(task_dir)
    _atomic_write_json(task_dir / "status.json", status)


def load_status(task_dir: Path) -> Dict[str, dict]:
    path = task_dir / "status.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def append_log(task_dir: Path, line: str) -> None:
    logs_dir = task_dir / "logs"
    ensure_dir(logs_dir)
    log_path = logs_dir / "run.log"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line.rstrip() + "\n")


def write_success_list(task_dir: Path, emails: Iterable[str]) -> None:
    path = task_dir / "success.txt"
    with path.open("w", encoding="utf-8") as f:
        for email in emails:
            f.write(email + "\n")


def write_cooldown_list(task_dir: Path, items: Iterable[Tuple[str, str, float]]) -> None:
    path = task_dir / "cooldown.txt"
    with path.open("w", encoding="utf-8") as f:
        for email, reason, ts in items:
            f.write(f"{email}----{reason}----{ts}\n")
