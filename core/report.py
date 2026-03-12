# -*- coding: utf-8 -*-
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def summarize_status(status_map: Dict[str, dict]) -> Dict[str, int]:
    total = len(status_map)
    success = sum(1 for v in status_map.values() if v.get("status") == "success")
    ignored = sum(1 for v in status_map.values() if v.get("status") == "ignored")
    failed = sum(1 for v in status_map.values() if v.get("status") == "fail")
    pending = total - success - ignored - failed
    return {
        "total": total,
        "success": success,
        "ignored": ignored,
        "failed": failed,
        "pending": pending,
    }


def _write_list(path: Path, items: List[str]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for item in items:
            f.write(item + "\n")


def write_run_reports(
    task_dir: Path,
    run_label: str,
    params: Dict,
    run_stats: Dict,
    reason_counts: Dict[str, int],
    reason_emails: Dict[str, List[str]],
    advice_map: Dict[str, str],
    status_map: Dict[str, dict],
) -> Path:
    reports_dir = task_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "run_label": run_label,
        "generated_at": _now_iso(),
        "params": params,
        "run_stats": run_stats,
        "status_summary": summarize_status(status_map),
        "reason_counts": reason_counts,
    }

    json_path = reports_dir / f"run_{run_label}.json"
    with json_path.open("w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    # 明细列表
    failed_list = []
    pending_list = []
    ignored_list = []
    for email, st in status_map.items():
        status = st.get("status")
        if status == "fail":
            failed_list.append(f"{email}----{st.get('last_reason', '')}")
        elif status == "pending":
            pending_list.append(email)
        elif status == "ignored":
            ignored_list.append(email)

    _write_list(reports_dir / f"failed_{run_label}.txt", failed_list)
    _write_list(reports_dir / f"pending_{run_label}.txt", pending_list)
    _write_list(reports_dir / f"ignored_{run_label}.txt", ignored_list)

    # Markdown 概览
    md_path = reports_dir / f"run_{run_label}.md"
    with md_path.open("w", encoding="utf-8") as f:
        f.write(f"# OAuthReforge 运行报告 - {run_label}\n\n")
        f.write(f"生成时间: {summary['generated_at']}\n\n")
        f.write("## 运行参数\n")
        for k, v in (params or {}).items():
            f.write(f"- {k}: {v}\n")
        f.write("\n## 本轮统计\n")
        for k, v in (run_stats or {}).items():
            f.write(f"- {k}: {v}\n")
        f.write("\n## 全量状态\n")
        for k, v in summary["status_summary"].items():
            f.write(f"- {k}: {v}\n")

        if reason_counts:
            f.write("\n## 失败原因分布与建议\n")
            for reason, count in sorted(reason_counts.items(), key=lambda x: x[1], reverse=True):
                advice = advice_map.get(reason, "建议检查代理/邮箱配置或降低并发后重试。")
                f.write(f"- {reason}: {count}\\n  建议: {advice}\n")
                emails = reason_emails.get(reason, [])
                if emails:
                    sample = ", ".join(emails[:5])
                    more = "" if len(emails) <= 5 else f" 等 {len(emails)} 个"
                    f.write(f"  示例: {sample}{more}\n")

    return md_path


def rebuild_report_index(reports_dir: Path) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    runs = []
    for path in reports_dir.glob("run_*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        run_label = data.get("run_label", path.stem.replace("run_", ""))
        generated_at = data.get("generated_at", "")
        run_stats = data.get("run_stats", {})
        runs.append({
            "run_label": run_label,
            "generated_at": generated_at,
            "run_stats": run_stats,
            "json": path.name,
            "md": f"run_{run_label}.md",
        })

    runs.sort(key=lambda x: x.get("generated_at") or "", reverse=True)

    index_json = reports_dir / "index.json"
    with index_json.open("w", encoding="utf-8") as f:
        json.dump({"runs": runs}, f, ensure_ascii=False, indent=2)

    index_md = reports_dir / "index.md"
    with index_md.open("w", encoding="utf-8") as f:
        f.write("# OAuthReforge 运行报告索引\n\n")
        if not runs:
            f.write("暂无报告\n")
            return index_md
        f.write("| 运行 | 时间 | ok | fail | 冷却跳过 | 限制跳过 | 报告 |\n")
        f.write("| --- | --- | --- | --- | --- | --- | --- |\n")
        for item in runs:
            stats = item.get("run_stats", {})
            f.write(
                f"| {item['run_label']} | {item.get('generated_at','')} | "
                f"{stats.get('ok',0)} | {stats.get('fail',0)} | "
                f"{stats.get('cooldown_skipped',0)} | {stats.get('limited_skipped',0)} | "
                f"{item['md']} |\n"
            )

    return index_md
