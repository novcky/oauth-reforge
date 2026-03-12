# -*- coding: utf-8 -*-
import re
import sys
import time
import threading
import shutil
import unicodedata
from pathlib import Path
from datetime import datetime


class TaskLogger:
    def __init__(
        self,
        task_dir: Path,
        run_label: str = "",
        console_verbose: bool = False,
        progress_interval: float = 2.0,
        detail_to_main: bool = False,
        progress_inline: bool = True,
    ):
        logs_dir = task_dir / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        if not run_label:
            run_label = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.run_label = run_label
        self.log_path = logs_dir / f"run_{run_label}.log"
        self.detail_path = logs_dir / f"detail_{run_label}.log"
        self.detail_dir = logs_dir / f"detail_{run_label}"
        self.detail_dir.mkdir(parents=True, exist_ok=True)
        self.console_verbose = console_verbose
        self.progress_interval = progress_interval
        self.detail_to_main = detail_to_main
        self.progress_inline = progress_inline
        self._last_progress_ts = 0.0
        self._last_progress_len = 0
        self._lock = threading.Lock()
        self._console_view = None

    def _safe_name(self, name: str) -> str:
        # 使用安全文件名，避免特殊字符导致无法落盘
        safe = re.sub(r"[^a-zA-Z0-9._-]+", "_", name.strip())
        return safe[:120] if safe else "unknown"

    def _emit(
        self,
        level: str,
        msg: str,
        to_console: bool = True,
        to_detail: bool = False,
        to_main: bool = True,
    ) -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] [{level}] {msg.rstrip()}"
        with self._lock:
            if to_console and self._console_view and self._console_view.active:
                # 通道视图场景下先清空通道行，避免日志覆盖
                self._console_view.clear_locked()
            elif to_console and self._last_progress_len > 0:
                # 先清空单行进度，避免覆盖
                print("\r" + (" " * self._last_progress_len) + "\r", end="")
                self._last_progress_len = 0
            if to_console:
                print(line)
            if to_main:
                with self.log_path.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            if to_detail:
                with self.detail_path.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            if to_console and self._console_view and self._console_view.active:
                # 输出日志后重绘通道视图，保持界面完整
                self._console_view.redraw_locked()

    def info(self, msg: str) -> None:
        self._emit("INFO", msg, to_console=True)

    def info_only(self, msg: str) -> None:
        # 仅记录到主日志，减少控制台噪音
        self._emit("INFO", msg, to_console=False, to_detail=False, to_main=True)

    def warn(self, msg: str) -> None:
        self._emit("WARN", msg, to_console=True)

    def error(self, msg: str) -> None:
        self._emit("ERROR", msg, to_console=True)

    def detail(self, msg: str) -> None:
        # 详细日志默认仅落盘，避免并发输出干扰阅读
        self._emit(
            "DETAIL",
            msg,
            to_console=self.console_verbose,
            to_detail=True,
            to_main=self.detail_to_main,
        )

    def event(self, msg: str) -> None:
        # 高频事件默认仅写入主日志，控制台可选输出
        self._emit("EVENT", msg, to_console=self.console_verbose, to_detail=False, to_main=True)

    def detail_for(self, key: str, msg: str) -> None:
        safe = self._safe_name(key)
        detail_path = self.detail_dir / f"{safe}.log"
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] [DETAIL] {msg.rstrip()}"
        with self._lock:
            if self.console_verbose and self._console_view and self._console_view.active:
                self._console_view.clear_locked()
            elif self.console_verbose and self._last_progress_len > 0:
                print("\r" + (" " * self._last_progress_len) + "\r", end="")
                self._last_progress_len = 0
            if self.console_verbose:
                print(line)
            with self.detail_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
            with detail_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
            if self.console_verbose and self._console_view and self._console_view.active:
                self._console_view.redraw_locked()

    def progress(self, msg: str, force: bool = False) -> None:
        if self._console_view and self._console_view.active:
            # 通道视图开启时，避免单行进度条干扰界面
            return
        now = time.time()
        if force or (now - self._last_progress_ts) >= self.progress_interval:
            self._last_progress_ts = now
            if self.progress_inline:
                line = msg.rstrip()
                with self._lock:
                    padded = line
                    if len(padded) < self._last_progress_len:
                        padded += " " * (self._last_progress_len - len(padded))
                    print("\r" + padded, end="")
                    self._last_progress_len = len(padded)
                    if force:
                        print("")
                        self._last_progress_len = 0
                if force:
                    # 完成时写入日志
                    self._emit("PROGRESS", msg, to_console=False)
            else:
                self._emit("PROGRESS", msg, to_console=True)

    def create_channel_view(self, channel_count: int, enabled: bool = True):
        if not enabled:
            return None
        view = ConsoleChannelView(channel_count, lock=self._lock)
        if not view.active:
            return None
        self._console_view = view
        return view

    def clear_console_view(self) -> None:
        if not self._console_view:
            return
        with self._lock:
            self._console_view.clear_locked()
            self._console_view = None


class ConsoleChannelView:
    def __init__(self, channel_count: int, lock: threading.Lock = None, stream=None):
        self._stream = stream or sys.stdout
        self._lock = lock or threading.Lock()
        self.active = bool(getattr(self._stream, "isatty", lambda: False)())
        self._rendered_lines = 0
        self._last_lines = []
        self._summary = ""
        self._channels = []
        for _ in range(channel_count):
            self._channels.append({
                "status": "idle",
                "email": "",
                "step": "",
                "started_monotonic": 0.0,
                "last_result": "",
                "last_reason": "",
                "last_email": "",
                "last_cost": None,
            })

    def set_summary(self, summary: str) -> None:
        if not self.active:
            return
        with self._lock:
            self._summary = summary or ""
            self._render_locked()

    def set_running(self, channel_id: int, email: str, step: str, started_monotonic: float) -> None:
        if not self.active:
            return
        idx = max(0, channel_id - 1)
        with self._lock:
            ch = self._channels[idx]
            ch["status"] = "running"
            ch["email"] = email or ""
            ch["step"] = step or ""
            ch["started_monotonic"] = started_monotonic or time.monotonic()
            self._render_locked()

    def set_step(self, channel_id: int, step: str) -> None:
        if not self.active:
            return
        idx = max(0, channel_id - 1)
        with self._lock:
            ch = self._channels[idx]
            ch["step"] = step or ""
            self._render_locked()

    def set_idle(
        self,
        channel_id: int,
        result: str = "",
        reason: str = "",
        email: str = "",
        cost: float = None,
    ) -> None:
        if not self.active:
            return
        idx = max(0, channel_id - 1)
        with self._lock:
            ch = self._channels[idx]
            ch["status"] = "idle"
            ch["email"] = ""
            ch["step"] = ""
            if result:
                ch["last_result"] = result
                ch["last_reason"] = reason or ""
                ch["last_email"] = email or ""
                ch["last_cost"] = cost
            self._render_locked()

    def clear_locked(self) -> None:
        if not self.active or self._rendered_lines <= 0:
            return
        # 清空已渲染的多行通道视图，避免日志被覆盖
        for i in range(self._rendered_lines):
            self._stream.write("\r\x1b[2K")
            if i < self._rendered_lines - 1:
                self._stream.write("\x1b[1A")
        self._stream.write("\r")
        self._stream.flush()
        self._rendered_lines = 0

    def redraw_locked(self) -> None:
        if not self.active or not self._last_lines:
            return
        for idx, line in enumerate(self._last_lines):
            if idx > 0:
                self._stream.write("\n")
            self._stream.write(line)
        self._stream.flush()
        self._rendered_lines = len(self._last_lines)

    def _render_locked(self) -> None:
        lines = self._build_lines_locked()
        self._last_lines = lines
        if not lines:
            self.clear_locked()
            return
        self.clear_locked()
        for idx, line in enumerate(lines):
            if idx > 0:
                self._stream.write("\n")
            self._stream.write(line)
        self._stream.flush()
        self._rendered_lines = len(lines)

    def _build_lines_locked(self) -> list:
        width = shutil.get_terminal_size((120, 20)).columns
        width = max(40, width)
        lines = []
        now = time.monotonic()
        for idx, ch in enumerate(self._channels, 1):
            line = self._format_channel_line(idx, ch, now)
            lines.append(self._fit_line(line, width))
        if self._summary:
            lines.append(self._fit_line(self._summary, width))
        return lines

    def _format_channel_line(self, idx: int, ch: dict, now: float) -> str:
        if ch.get("status") == "running":
            email = ch.get("email") or "-"
            step = ch.get("step") or "-"
            started = float(ch.get("started_monotonic") or 0.0)
            elapsed = max(0.0, now - started) if started else 0.0
            return f"通道 {idx} | 运行中 | {email} | step={step} | {elapsed:.0f}s"
        line = f"通道 {idx} | 空闲"
        last = ch.get("last_result") or ""
        if last:
            parts = [line, f"上次 {last}"]
            if ch.get("last_email"):
                parts.append(ch.get("last_email"))
            if ch.get("last_reason"):
                parts.append(ch.get("last_reason"))
            if ch.get("last_cost") is not None:
                parts.append(f"{float(ch.get('last_cost') or 0.0):.0f}s")
            return " | ".join(parts)
        return line

    def _fit_line(self, line: str, width: int) -> str:
        if self._display_width(line) <= width:
            return line
        if width <= 0:
            return ""
        if width <= 3:
            return self._truncate_to_width(line, width)
        return self._truncate_to_width(line, width - 3) + "..."

    def _char_width(self, ch: str) -> int:
        if not ch:
            return 0
        if unicodedata.combining(ch):
            return 0
        if unicodedata.east_asian_width(ch) in {"W", "F"}:
            return 2
        return 1

    def _display_width(self, text: str) -> int:
        return sum(self._char_width(ch) for ch in text)

    def _truncate_to_width(self, text: str, width: int) -> str:
        if width <= 0:
            return ""
        current = 0
        out = []
        for ch in text:
            w = self._char_width(ch)
            if current + w > width:
                break
            out.append(ch)
            current += w
        return "".join(out)
