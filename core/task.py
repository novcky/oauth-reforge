# -*- coding: utf-8 -*-
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from .storage import load_task, save_task


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Task:
    task_id: str
    task_dir: Path
    data: Dict

    @staticmethod
    def load(task_dir: Path) -> "Task":
        data = load_task(task_dir)
        task_id = data.get("task_id") or task_dir.name
        return Task(task_id=task_id, task_dir=task_dir, data=data)

    def save(self) -> None:
        self.data["updated_at"] = _now_iso()
        save_task(self.task_dir, self.data)

    def mark_completed(self) -> None:
        self.data["status"] = "completed"
        self.save()

    def update_progress(self, status_map: Dict[str, dict]) -> None:
        total = len(status_map)
        success = sum(1 for v in status_map.values() if v.get("status") == "success")
        ignored = sum(1 for v in status_map.values() if v.get("status") == "ignored")
        failed = sum(1 for v in status_map.values() if v.get("status") == "fail")
        pending = total - success - ignored - failed
        self.data["progress"] = {
            "total": total,
            "success": success,
            "ignored": ignored,
            "failed": failed,
            "pending": pending,
        }
        if total > 0 and pending == 0 and failed == 0:
            # 全部成功或忽略才能视为完成
            self.data["status"] = "completed"
        else:
            self.data["status"] = "active"
        self.save()


def build_initial_status(accounts: List[dict]) -> Dict[str, dict]:
    status = {}
    for item in accounts:
        email = item["email"]
        status[email] = {
            "status": "pending",
            "attempts": 0,
            "last_reason": "",
            "last_ts": 0.0,
        }
    return status
