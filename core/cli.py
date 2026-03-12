# -*- coding: utf-8 -*-
import os
import sys
from pathlib import Path
from datetime import datetime

from .constants import (
    DEFAULT_COOLDOWN_HOURS,
    DEFAULT_COOLDOWN_OTP_HOURS,
    DEFAULT_DUCKMAIL_API_BASE,
    DEFAULT_OTP_TIMEOUT,
    DEFAULT_STAGGER,
    DEFAULT_WORKERS,
)
from .config import load_config, resolve_proxy, proxy_source
from .logger import TaskLogger
from .runner import refresh_lists, run_task, summarize_status
from .storage import (
    load_accounts,
    load_status,
    save_accounts,
    save_status,
)
from .task import Task, build_initial_status
from .utils import parse_accounts_file


def _prompt(text: str, default: str = "") -> str:
    if default:
        tip = f" (默认 {default})"
    else:
        tip = ""
    return input(f"{text}{tip}: ").strip() or default


def _prompt_int(text: str, default: int) -> int:
    raw = input(f"{text} (默认 {default}): ").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return default


def _prompt_int_allow_zero(text: str, default: int) -> int:
    raw = input(f"{text} (默认 {default}): ").strip()
    if raw.isdigit():
        return int(raw)
    return default


def _prompt_float(text: str, default: float) -> float:
    raw = input(f"{text} (默认 {default}): ").strip()
    try:
        val = float(raw)
        if val > 0:
            return val
    except Exception:
        pass
    return default


def _prompt_yes_no(text: str, default: bool) -> bool:
    default_tip = "y" if default else "n"
    raw = input(f"{text} (默认 {default_tip}): ").strip().lower()
    if not raw:
        return default
    return raw == "y"


def _coerce_bool(val) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val.strip().lower() in {"1", "true", "yes", "y"}
    return bool(val)


def _normalize_console_view(val) -> str:
    if isinstance(val, bool):
        return "channels" if val else "single"
    raw = str(val).strip().lower()
    if raw in {"channels", "channel", "on", "true", "1", "yes", "y"}:
        return "channels"
    if raw in {"single", "off", "false", "0", "no", "n"}:
        return "single"
    return "channels"


def _resolve_proxy(runtime_cfg: dict, adjust_more: bool) -> tuple:
    base_proxy = resolve_proxy(runtime_cfg)
    base_source = proxy_source(runtime_cfg, base_proxy)
    if not adjust_more:
        return base_proxy, base_source
    chosen = _choose_proxy(base_proxy)
    if chosen != base_proxy:
        if chosen:
            return chosen, "手动输入"
        return "", "未使用"
    return base_proxy, base_source


def _check_dependencies() -> None:
    # 提前检查关键依赖，避免用户输入一堆参数后才失败
    try:
        import curl_cffi  # noqa: F401
    except Exception:
        print("[Error] 缺少依赖 curl_cffi，无法执行 OAuth 请求。")
        print("请先安装: uv add curl_cffi 或 pip install curl_cffi")
        sys.exit(1)


def _choose_proxy(default_proxy: str) -> str:
    proxy = default_proxy or ""
    if proxy:
        print(f"[Info] 检测到默认代理: {proxy}")
        use_default = input("使用此代理? (Y/n): ").strip().lower()
        if use_default == "n":
            proxy = input("输入代理地址 (留空=不使用代理): ").strip() or ""
        return proxy

    env_proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") \
        or os.environ.get("ALL_PROXY") or os.environ.get("all_proxy")
    if env_proxy:
        print(f"[Info] 检测到环境变量代理: {env_proxy}")
        use_env = input("使用此代理? (Y/n): ").strip().lower()
        if use_env == "n":
            proxy = input("输入代理地址 (留空=不使用代理): ").strip() or ""
        else:
            proxy = env_proxy
    else:
        proxy = input("输入代理地址 (如 http://127.0.0.1:7890，留空=不使用代理): ").strip() or ""

    return proxy


def _list_tasks(results_dir: Path) -> list:
    if not results_dir.exists():
        return []
    dirs = [p for p in results_dir.iterdir() if p.is_dir()]
    return sorted(dirs, key=lambda p: p.stat().st_mtime, reverse=True)


def _format_progress(task_data: dict) -> str:
    progress = task_data.get("progress") or {}
    if not progress:
        return "进度未知"
    total = progress.get("total", 0)
    success = progress.get("success", 0)
    failed = progress.get("failed", 0)
    ignored = progress.get("ignored", 0)
    pending = progress.get("pending", 0)
    return f"{success}/{total} 成功 | 失败 {failed} | 忽略 {ignored} | 待处理 {pending}"


def _select_task(results_dir: Path) -> Path:
    tasks = _list_tasks(results_dir)
    if not tasks:
        return None
    print("\n未完成任务:")
    active = []
    for t in tasks:
        task = Task.load(t)
        if task.data.get("status") != "completed":
            active.append(t)
    if not active:
        return None
    for idx, t in enumerate(active, 1):
        task = Task.load(t)
        progress = _format_progress(task.data)
        print(f"  {idx}. {t.name} | {progress}")
    pick = input("选择任务编号继续 (回车跳过): ").strip()
    if pick.isdigit():
        i = int(pick)
        if 1 <= i <= len(active):
            return active[i - 1]
    return None


def _ensure_task_dir(results_dir: Path, base_name: str) -> Path:
    task_dir = results_dir / base_name
    if not task_dir.exists():
        return task_dir
    # 重名时追加时间戳，提升可读性
    ts = datetime.now().strftime("%y%m%d-%H%M%S")
    cand = results_dir / f"{base_name}-{ts}"
    if not cand.exists():
        return cand
    seq = 2
    while True:
        cand = results_dir / f"{base_name}-{ts}-{seq}"
        if not cand.exists():
            return cand
        seq += 1


def _init_task(results_dir: Path, input_path: Path) -> Task:
    base_name = input_path.stem
    task_dir = _ensure_task_dir(results_dir, base_name)
    task_dir.mkdir(parents=True, exist_ok=True)

    accounts = parse_accounts_file(input_path)
    if not accounts:
        print("[Error] 输入文件未解析出任何账号")
        sys.exit(1)

    save_accounts(task_dir, accounts)
    status_map = build_initial_status(accounts)
    save_status(task_dir, status_map)

    task = Task(task_id=task_dir.name, task_dir=task_dir, data={
        "task_id": task_dir.name,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "active",
        "input_file": str(input_path),
        "params": {},
        "progress": {},
    })
    task.save()
    return task


def _prompt_ignore(status_map: dict) -> None:
    candidates = [e for e, st in status_map.items() if st.get("status") not in {"success", "ignored"}]
    if not candidates:
        print("当前无可忽略账号")
        return
    print("可忽略账号列表:")
    for idx, email in enumerate(candidates, 1):
        print(f"  {idx}. {email}")
    raw = input("输入要忽略的编号(多个用逗号)或邮箱: ").strip()
    if not raw:
        return

    targets = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if part.isdigit():
            i = int(part)
            if 1 <= i <= len(candidates):
                targets.add(candidates[i - 1])
        else:
            targets.add(part)

    for email in targets:
        if email in status_map:
            status_map[email]["status"] = "ignored"
            status_map[email]["last_reason"] = "manual_ignore"
            status_map[email]["ignored_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _calc_counts(status_map: dict) -> dict:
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


def main():
    base_dir = Path(__file__).resolve().parent.parent
    results_dir = base_dir / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    config_data, config_path, config_ok = load_config(base_dir)
    defaults_cfg = config_data.get("defaults", {}) if isinstance(config_data, dict) else {}
    runtime_cfg = config_data.get("runtime", {}) if isinstance(config_data, dict) else {}

    print("=" * 60)
    print("  OAuthReforge")
    print("=" * 60)

    _check_dependencies()

    task_dir = _select_task(results_dir)
    if task_dir is None:
        default_input = str(base_dir / "registered_accounts.txt")
        input_path = Path(_prompt("输入 registered_accounts.txt 路径", default_input))
        if not input_path.exists():
            print(f"[Error] 文件不存在: {input_path}")
            sys.exit(1)
        task = _init_task(results_dir, input_path)
    else:
        task = Task.load(task_dir)

    accounts = load_accounts(task.task_dir)
    status_map = load_status(task.task_dir)

    # 运行参数（沿用任务历史参数作为默认值）
    prev_params = task.data.get("params", {}) if task.data else {}
    # 规则：继续任务优先沿用历史参数，新任务使用 config.json/defaults
    def _pick_default(key: str, fallback, cast=None):
        if key in prev_params:
            val = prev_params.get(key)
        elif key in defaults_cfg:
            val = defaults_cfg.get(key)
        else:
            val = fallback
        if val is None:
            return fallback
        if cast is None:
            return val
        try:
            return cast(val)
        except Exception:
            return fallback

    workers = _prompt_int("并发数", _pick_default("workers", DEFAULT_WORKERS, int))
    adjust_more = _prompt_yes_no("是否详细调整默认参数?", False)
    if adjust_more:
        otp_timeout = _prompt_int("OTP 等待秒数", _pick_default("otp_timeout", DEFAULT_OTP_TIMEOUT, int))
        stagger = _prompt_float("启动间隔(秒)", _pick_default("stagger", DEFAULT_STAGGER, float))
        cooldown_hours = _prompt_float("冷却时长(小时)", _pick_default("cooldown_hours", DEFAULT_COOLDOWN_HOURS, float))
        cooldown_otp_hours = _prompt_float("OTP 冷却时长(小时)", _pick_default("cooldown_otp_hours", DEFAULT_COOLDOWN_OTP_HOURS, float))
        limit = _prompt_int_allow_zero("本轮账号数限制(0=不限)", _pick_default("limit", 0, int))
        console_verbose = _prompt_yes_no("是否输出详细日志到控制台?", _coerce_bool(_pick_default("console_verbose", False)))
        default_view = _normalize_console_view(_pick_default("console_view", "channels"))
        console_view = "channels" if _prompt_yes_no("是否启用通道视图?", default_view == "channels") else "single"
    else:
        otp_timeout = _pick_default("otp_timeout", DEFAULT_OTP_TIMEOUT, int)
        stagger = _pick_default("stagger", DEFAULT_STAGGER, float)
        cooldown_hours = _pick_default("cooldown_hours", DEFAULT_COOLDOWN_HOURS, float)
        cooldown_otp_hours = _pick_default("cooldown_otp_hours", DEFAULT_COOLDOWN_OTP_HOURS, float)
        limit = _pick_default("limit", 0, int)
        console_verbose = _coerce_bool(_pick_default("console_verbose", False))
        console_view = _normalize_console_view(_pick_default("console_view", "channels"))

    duckmail_bearer = os.environ.get("DUCKMAIL_BEARER", "")
    if not duckmail_bearer:
        duckmail_bearer = str(runtime_cfg.get("duckmail_bearer", "")).strip()
    if not duckmail_bearer:
        duckmail_bearer = input("输入 DUCKMAIL_BEARER (留空可能失败): ").strip()

    duckmail_api_base = os.environ.get("DUCKMAIL_API_BASE") or runtime_cfg.get("duckmail_api_base") or DEFAULT_DUCKMAIL_API_BASE

    params = {
        "workers": workers,
        "otp_timeout": otp_timeout,
        "stagger": stagger,
        "cooldown_hours": cooldown_hours,
        "cooldown_otp_hours": cooldown_otp_hours,
        "limit": limit,
        "console_verbose": console_verbose,
        "console_view": console_view,
    }
    task.data["params"] = params
    task.save()

    logger = TaskLogger(task.task_dir, console_verbose=console_verbose)
    proxy, proxy_src = _resolve_proxy(runtime_cfg, adjust_more)
    param_source = "任务历史参数" if prev_params else ("config.json" if config_ok else "内置默认")
    if config_path and config_ok:
        config_desc = str(config_path)
    elif config_path and not config_ok:
        config_desc = f"{config_path} (读取失败)"
    else:
        config_desc = "未配置"
    logger.info("------------------------------------------------------------")
    logger.info(f"[Run] 任务: {task.task_id}")
    logger.info(f"[Run] 参数来源: {param_source} | 详细调整: {'是' if adjust_more else '否'}")
    logger.info(f"[Run] 并发 {workers} | OTP {otp_timeout}s | 间隔 {stagger}s | 限制 {limit}")
    logger.info(f"[Run] 冷却 {cooldown_hours}h | OTP 冷却 {cooldown_otp_hours}h")
    logger.info(f"[Run] 代理: {proxy or '无'} ({proxy_src})")
    logger.info(f"[Run] DUCKMAIL_BEARER: {'已配置' if duckmail_bearer else '未配置'}")
    logger.info(f"[Run] 控制台视图: {'通道' if console_view == 'channels' else '单行'}")
    logger.info(f"[Run] 配置文件: {config_desc}")
    logger.info("------------------------------------------------------------")
    if not duckmail_bearer:
        logger.warn("[Run] DUCKMAIL_BEARER 未配置，邮箱 token 获取可能失败")
    logger.info_only(f"[Task] 输出目录: {task.task_dir}")
    logger.info_only(f"[Task] 日志: {logger.log_path}")
    logger.info_only(f"[Task] 详细日志: {logger.detail_path}")
    logger.info_only(f"[Task] 账号详情目录: {logger.detail_dir}")
    logger.info_only(f"[Task] 报告索引: {task.task_dir / 'reports' / 'index.md'}")
    ignore_cooldown_next = False
    while True:
        run_params = dict(params)
        if ignore_cooldown_next:
            # 忽略冷却属于高风险操作，仅对本轮生效
            run_params["ignore_cooldown"] = True
            logger.warn("[Run] 本轮将忽略冷却，可能触发风控或限流")

        result = run_task(
            task_dir=task.task_dir,
            accounts=accounts,
            status_map=status_map,
            params=run_params,
            runtime={
                "proxy": proxy or None,
                "duckmail_bearer": duckmail_bearer,
                "duckmail_api_base": duckmail_api_base,
            },
            logger=logger,
        )
        ignore_cooldown_next = False
        task.update_progress(status_map)

        if task.data.get("status") == "completed":
            print("\n[Info] 任务已完成")
            break

        summary = summarize_status(accounts, status_map, cooldown_hours, cooldown_otp_hours)
        logger.info(
            "[Run] 回合结束: "
            f"本轮 ok={result.get('ok', 0)} fail={result.get('fail', 0)} | "
            f"当前失败 {summary['failed']} | 待处理 {summary['pending']} | 冷却 {summary['cooldown_skipped']}"
        )
        if summary["pending"] == 0 and summary["failed"] > 0:
            logger.info("[Run] 任务未完成：仍存在失败账号，可选择继续重试或手动忽略")

        print("\n操作选项:")
        print("  1. 继续跑一轮")
        print("  2. 标记忽略")
        print("  3. 忽略冷却跑一轮（高风险）")
        print("  4. 退出")
        choice = input("选择(1-4): ").strip()
        if choice == "2":
            _prompt_ignore(status_map)
            save_status(task.task_dir, status_map)
            refresh_lists(task.task_dir, status_map, cooldown_hours, cooldown_otp_hours)
            task.update_progress(status_map)
        elif choice == "3":
            ignore_cooldown_next = True
        elif choice == "4":
            break


if __name__ == "__main__":
    main()
