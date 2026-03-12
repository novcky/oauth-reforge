# -*- coding: utf-8 -*-
import json
import time
import threading
from queue import Queue
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

from .constants import COOLDOWN_REASONS, OTP_REASONS
from .logger import TaskLogger
from .report import rebuild_report_index, write_run_reports
from .storage import save_status, write_cooldown_list, write_success_list
from .utils import build_token_json


def _is_in_cooldown(reason: str, last_ts: float, cooldown_hours: float, cooldown_otp_hours: float) -> bool:
    if not reason or reason not in COOLDOWN_REASONS:
        return False
    now_ts = time.time()
    # OTP 类错误单独缩短冷却，避免长时间阻塞可恢复账号
    ttl = cooldown_otp_hours * 3600 if reason in OTP_REASONS else cooldown_hours * 3600
    return (now_ts - last_ts) < ttl


def _select_candidates(
    accounts: List[dict],
    status_map: Dict[str, dict],
    cooldown_hours: float,
    cooldown_otp_hours: float,
    ignore_cooldown: bool = False,
) -> Tuple[List[dict], int, int]:
    selected = []
    cooldown_hits = 0
    cooldown_skipped = 0
    for item in accounts:
        email = item["email"]
        st = status_map.get(email, {})
        if st.get("status") in {"success", "ignored"}:
            continue
        # 冷却期内默认跳过，避免重复触发风控或无效请求
        if _is_in_cooldown(st.get("last_reason", ""), float(st.get("last_ts", 0.0) or 0.0), cooldown_hours, cooldown_otp_hours):
            cooldown_hits += 1
            if not ignore_cooldown:
                cooldown_skipped += 1
                continue
        selected.append(item)
    return selected, cooldown_hits, cooldown_skipped


def _normalize_reason(reason: str) -> str:
    # 归一化异常原因用于统计，避免长异常字符串淹没可读性
    if not reason:
        return "unknown"
    if reason.startswith("duckmail_token_exception"):
        return "duckmail_token_exception"
    if reason.startswith("duckmail_token_status="):
        return reason
    return reason


def _render_progress_bar(done: int, total: int, width: int = 24) -> str:
    if total <= 0:
        return "[????????????????????????]"
    filled = int(width * done / total)
    if filled > width:
        filled = width
    bar = "#" * filled + "-" * (width - filled)
    percent = int(100 * done / total)
    return f"[{bar}] {percent}%"


def summarize_status(
    accounts: List[dict],
    status_map: Dict[str, dict],
    cooldown_hours: float,
    cooldown_otp_hours: float,
    ignore_cooldown: bool = False,
) -> Dict[str, int]:
    total = len(accounts)
    success = sum(1 for v in status_map.values() if v.get("status") == "success")
    ignored = sum(1 for v in status_map.values() if v.get("status") == "ignored")
    failed = sum(1 for v in status_map.values() if v.get("status") == "fail")
    pending = total - success - ignored - failed
    candidates, cooldown_hits, cooldown_skipped = _select_candidates(
        accounts,
        status_map,
        cooldown_hours,
        cooldown_otp_hours,
        ignore_cooldown=ignore_cooldown,
    )
    retryable_failed = 0
    for item in candidates:
        st = status_map.get(item["email"], {})
        if st.get("status") == "fail":
            retryable_failed += 1
    return {
        "total": total,
        "success": success,
        "ignored": ignored,
        "failed": failed,
        "pending": pending,
        "cooldown_hits": cooldown_hits,
        "cooldown_skipped": cooldown_skipped,
        "retryable_failed": retryable_failed,
        "executable": len(candidates),
    }


def refresh_lists(
    task_dir: Path,
    status_map: Dict[str, dict],
    cooldown_hours: float,
    cooldown_otp_hours: float,
) -> None:
    success_emails = [e for e, v in status_map.items() if v.get("status") == "success"]
    write_success_list(task_dir, success_emails)

    cooldown_items = []
    for email, st in status_map.items():
        reason = st.get("last_reason", "")
        last_ts = float(st.get("last_ts", 0.0) or 0.0)
        if _is_in_cooldown(reason, last_ts, cooldown_hours, cooldown_otp_hours):
            cooldown_items.append((email, reason, last_ts))
    write_cooldown_list(task_dir, cooldown_items)


def run_task(
    task_dir: Path,
    accounts: List[dict],
    status_map: Dict[str, dict],
    params: Dict,
    runtime: Dict,
    logger: TaskLogger,
) -> Dict:
    workers = int(params.get("workers", 1))
    otp_timeout = int(params.get("otp_timeout", 60))
    stagger = float(params.get("stagger", 0.0))
    cooldown_hours = float(params.get("cooldown_hours", 6.0))
    cooldown_otp_hours = float(params.get("cooldown_otp_hours", 1.0))
    ignore_cooldown = bool(params.get("ignore_cooldown", False))

    proxy = runtime.get("proxy")
    duckmail_bearer = runtime.get("duckmail_bearer") or ""
    duckmail_api_base = runtime.get("duckmail_api_base") or ""

    # 延迟导入，避免环境缺少依赖时在加载阶段崩溃
    try:
        from .oauth_client import OAuthClient  # pylint: disable=import-outside-toplevel
    except Exception as e:
        logger.error(f"依赖缺失，无法执行 OAuth：{e}")
        return {"ok": 0, "fail": 0, "skipped": 0}

    if proxy:
        logger.info_only(f"[Info] 使用代理: {proxy}")
    else:
        logger.info_only("[Info] 不使用代理")

    logger.info_only(
        "[Run] 本轮参数: "
        f"并发 {workers} | OTP {otp_timeout}s | 间隔 {stagger}s | "
        f"限制 {params.get('limit', 0)} | 忽略冷却 {'是' if ignore_cooldown else '否'}"
    )
    summary = summarize_status(accounts, status_map, cooldown_hours, cooldown_otp_hours, ignore_cooldown=ignore_cooldown)
    logger.info(
        "[Run] 任务状态: "
        f"总数 {summary['total']} | 成功 {summary['success']} | 失败 {summary['failed']} | "
        f"忽略 {summary['ignored']} | 待处理 {summary['pending']}"
    )
    if ignore_cooldown:
        logger.info(
            "[Run] 候选可执行 "
            f"{summary['executable']} = 待处理 {summary['pending']} + 可重试失败 {summary['retryable_failed']} | "
            f"冷却命中 {summary['cooldown_hits']} (已忽略)"
        )
    else:
        logger.info(
            "[Run] 候选可执行 "
            f"{summary['executable']} = 待处理 {summary['pending']} + 可重试失败 {summary['retryable_failed']} | "
            f"冷却跳过 {summary['cooldown_skipped']}"
        )

    candidates, cooldown_hits, cooldown_skipped = _select_candidates(
        accounts,
        status_map,
        cooldown_hours,
        cooldown_otp_hours,
        ignore_cooldown=ignore_cooldown,
    )
    limit = params.get("limit")
    limited_skipped = 0
    if isinstance(limit, int) and limit > 0 and len(candidates) > limit:
        limited_skipped = len(candidates) - limit
        candidates = candidates[:limit]

    if not candidates:
        if ignore_cooldown:
            logger.info(f"[Run] 当前没有可执行账号（冷却命中 {cooldown_hits}，已忽略）")
        else:
            logger.info(f"[Run] 当前没有可执行账号（冷却跳过 {cooldown_skipped}）")
        return {"ok": 0, "fail": 0, "skipped": 0}

    if limited_skipped:
        logger.info(f"[Run] 本轮限制 {limit}，实际执行 {len(candidates)}，限制跳过 {limited_skipped}")

    ok = 0
    fail = 0
    done = 0
    start_ts = time.monotonic()
    reason_counter = Counter()
    reason_emails = {}

    logger.info(f"[Run] 本轮将执行 {len(candidates)} 个账号 | 并发 {workers}")

    success_tokens_dir = task_dir / "success_tokens"
    success_tokens_dir.mkdir(parents=True, exist_ok=True)

    console_view = str(params.get("console_view", "channels")).strip().lower()
    channel_view = logger.create_channel_view(workers, enabled=(console_view == "channels"))
    total = len(candidates)

    def _build_summary_line(done_snapshot: int, ok_snapshot: int, fail_snapshot: int) -> str:
        elapsed = time.monotonic() - start_ts
        if elapsed < 0:
            elapsed = 0.0
        avg = elapsed / max(1, done_snapshot)
        eta = avg * max(0, total - done_snapshot)
        return f"总进度 | {done_snapshot}/{total} | ok={ok_snapshot} fail={fail_snapshot} | 并发 {workers} | ETA {eta:.0f}s"

    if channel_view:
        channel_view.set_summary(_build_summary_line(0, 0, 0))

    # 通道固定绑定线程，保证“通道号=线程号”便于用户识别
    state_lock = threading.Lock()

    def _relogin_one(channel_id: int, item: dict):
        email = item["email"]
        chatgpt_password = item["chatgpt_password"]
        email_pwd = item["email_pwd"]
        started = time.monotonic()

        if channel_view:
            channel_view.set_running(channel_id, email, "mail_token", started)
            # 通道视图阶段更新仅影响控制台显示，不写入日志
            progress_cb = lambda text: channel_view.set_step(channel_id, text)
        else:
            progress_cb = None
        client = OAuthClient(
            proxy=proxy,
            tag=f"relogin-{channel_id}",
            duckmail_bearer=duckmail_bearer,
            duckmail_api_base=duckmail_api_base,
            logger=logger,
            detail_key=email,
            progress_cb=progress_cb,
        )
        mail_token, err = client.get_mail_token(email, email_pwd)
        if not mail_token:
            logger.detail_for(email, f"[DuckMail] 获取 mail_token 失败: {err}")
            return email, False, err, started

        if channel_view:
            channel_view.set_step(channel_id, "oauth")
        tokens = client.perform_codex_oauth_login_http(
            email,
            chatgpt_password,
            mail_token=mail_token,
            otp_timeout=otp_timeout,
        )
        if tokens and tokens.get("access_token"):
            return email, True, tokens, started
        reason = client.last_oauth_error_code or "oauth_login_failed"
        return email, False, reason, started

    work_queue: Queue = Queue()

    def _worker(channel_id: int) -> None:
        nonlocal ok, fail, done
        # 通道线程从队列中拉取账号，直到遇到终止标记
        while True:
            item = work_queue.get()
            if item is None:
                if channel_view:
                    channel_view.set_idle(channel_id)
                break

            email, is_ok, payload, started = _relogin_one(channel_id, item)
            cost = time.monotonic() - started
            reason_text = "" if is_ok else str(payload)

            if is_ok:
                token_json = build_token_json(email, payload)
                token_path = success_tokens_dir / f"{email}.json"
                token_path.write_text(
                    json.dumps(token_json, ensure_ascii=False),
                    encoding="utf-8",
                )

            with state_lock:
                entry = status_map.get(email, {"attempts": 0})
                entry["attempts"] = int(entry.get("attempts", 0)) + 1
                entry["last_ts"] = time.time()
                if is_ok:
                    ok += 1
                    entry["status"] = "success"
                    entry["last_reason"] = ""
                else:
                    fail += 1
                    entry["status"] = "fail"
                    entry["last_reason"] = reason_text
                    norm_reason = _normalize_reason(reason_text)
                    reason_counter[norm_reason] += 1
                    reason_emails.setdefault(norm_reason, []).append(email)
                status_map[email] = entry
                # 并发线程共享计数，需要锁保护避免竞争
                done = ok + fail
                done_snapshot = done
                ok_snapshot = ok
                fail_snapshot = fail

            if is_ok:
                logger.event(f"{email}----ok")
            else:
                logger.event(f"{email}----fail----{reason_text}")

            if channel_view:
                channel_view.set_idle(channel_id, result="ok" if is_ok else "fail", reason=reason_text, email=email, cost=cost)
                channel_view.set_summary(_build_summary_line(done_snapshot, ok_snapshot, fail_snapshot))
            else:
                elapsed = time.monotonic() - start_ts
                if elapsed < 0:
                    elapsed = 0.0
                avg = elapsed / max(1, done_snapshot)
                eta = avg * max(0, total - done_snapshot)
                bar = _render_progress_bar(done_snapshot, total)
                logger.progress(
                    f"{bar} {done_snapshot}/{total} | 并发 {workers} | ok={ok_snapshot} fail={fail_snapshot} | ETA {eta:.0f}s | 当前 {email}",
                    force=(done_snapshot == total),
                )

    threads = []
    for channel_id in range(1, workers + 1):
        t = threading.Thread(target=_worker, args=(channel_id,))
        t.start()
        threads.append(t)

    for item in candidates:
        work_queue.put(item)
        if stagger and stagger > 0:
            time.sleep(stagger)

    for _ in range(workers):
        work_queue.put(None)

    for t in threads:
        t.join()

    if channel_view:
        logger.clear_console_view()

    # 持久化状态
    save_status(task_dir, status_map)

    # 生成成功名单与冷却名单
    refresh_lists(task_dir, status_map, cooldown_hours, cooldown_otp_hours)

    elapsed = time.monotonic() - start_ts
    if elapsed < 0:
        elapsed = 0.0
    avg = elapsed / max(1, done)
    logger.info("------------------------------------------------------------")
    logger.info(f"[Run] 本轮完成: ok={ok} fail={fail}")
    logger.info(f"[Run] 耗时 {elapsed:.1f}s | 平均 {avg:.1f}s/个")
    advice_map = {
        "invalid_state": "会话已失效，建议等待冷却后重试，适当降低并发/拉大间隔。",
        "wrong_email_otp": "验证码不匹配，确认邮件 token 与邮箱密码，避免复用旧邮件。",
        "otp_invalid": "验证码无效或过期，建议延长等待并避免频繁重试。",
        "otp_not_found": "未收到验证码，检查代理/邮箱 token，可适度提高 OTP 等待时间。",
        "max_check_attempts": "尝试次数过多，建议更长冷却后再试。",
        "rate_limit": "触发限流，降低并发、增加 stagger、延长冷却。",
        "account_deleted": "账号已删除/停用，建议手动忽略。",
        "duckmail_token_exception": "DuckMail 网络异常，检查代理连通性与 DUCKMAIL_BEARER。",
        "duckmail_token_status=401": "DuckMail 授权失败，检查 DUCKMAIL_BEARER 是否有效。",
        "missing_authorization_code": "授权码缺失，建议稍后重试或降低并发。",
        "authorize_continue_failed": "授权提交失败，检查代理与风控状态。",
        "authorize_bootstrap_failed": "授权初始化失败，检查代理与网络连通性。",
        "oauth_authorize_forbidden": "OAuth 被拒绝，建议更换代理或等待冷却。",
        "token_exchange_failed": "Token 交换失败，检查代理/限流情况。",
        "token_missing_access_token": "Token 响应缺少 access_token，建议重试。",
    }

    if reason_counter:
        max_count = max(reason_counter.values())
        logger.info("[Summary] 失败原因分布:")
        for reason, count in reason_counter.most_common():
            bar_line = "#" * max(1, int(20 * count / max_count))
            logger.info(f"  {reason:<20} {bar_line:<20} {count}")
        for reason, count in reason_counter.most_common():
            advice = advice_map.get(reason)
            if advice:
                logger.info(f"[Advice] {reason} x{count}: {advice}")
            else:
                logger.info(f"[Advice] {reason} x{count}: 建议检查代理/邮箱配置或降低并发后重试。")
    if cooldown_skipped or limited_skipped:
        logger.info(f"[Summary] 跳过: 冷却 {cooldown_skipped} | 限制 {limited_skipped}")

    run_stats = {
        "candidates": len(candidates),
        "ok": ok,
        "fail": fail,
        "cooldown_hits": cooldown_hits,
        "cooldown_skipped": cooldown_skipped,
        "limited_skipped": limited_skipped,
        "elapsed_sec": round(elapsed, 2),
        "avg_sec_per_item": round(avg, 2),
    }
    report_path = write_run_reports(
        task_dir=task_dir,
        run_label=logger.run_label,
        params=params,
        run_stats=run_stats,
        reason_counts=dict(reason_counter),
        reason_emails=reason_emails,
        advice_map=advice_map,
        status_map=status_map,
    )
    rebuild_report_index(task_dir / "reports")
    logger.info(f"[Report] 已生成报告: {report_path}")
    logger.info("------------------------------------------------------------")
    return {"ok": ok, "fail": fail, "skipped": 0}
