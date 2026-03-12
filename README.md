# OAuthReforge

中文 | English

## 中文

面向 DuckMail 账号的 Codex OAuth 续期工具。**只需要提供 `registered_accounts.txt`**，其余状态与结果全部写入任务目录，支持断点继续与手动忽略。

### 快速开始

```bash
python /root/OAuthReforge/run.py
```

### 依赖

- 必需依赖：`curl_cffi`
- 安装示例：`uv add curl_cffi`
- 或者：`pip install curl_cffi`

运行后会交互提示：
- 输入 `registered_accounts.txt` 路径（默认当前目录）
- 设置并发数
- 选择是否“详细调整默认参数”（默认否）
- 若未配置 `DUCKMAIL_BEARER` 才会提示输入
- 仅在“详细调整”时才会逐项询问代理、OTP、冷却等

### 配置文件（可选）

为减少交互，可在项目目录放置 `config.json`。没有该文件也可直接运行。

建议从 `config.example.json` 复制并修改：

```json
{
  "defaults": {
    "workers": 5,
    "otp_timeout": 60,
    "stagger": 0.8,
    "cooldown_hours": 6,
    "cooldown_otp_hours": 1,
    "limit": 0,
    "console_verbose": false,
    "console_view": "channels"
  },
  "runtime": {
    "proxy": "auto",
    "duckmail_bearer": "",
    "duckmail_api_base": "https://api.duckmail.sbs"
  }
}
```

优先级说明：
- **运行参数**：任务历史参数 > `config.json` > 内置默认
- **`DUCKMAIL_BEARER`**：环境变量 > `config.json` > 运行时提示输入
- **代理**：`config.json` 为 `auto` 时使用环境变量代理；为空字符串则不使用

### 运行流程

1. 选择“新任务”或“继续未完成任务”
2. （新任务）输入 `registered_accounts.txt` 路径并解析账号
3. 设置并发数
4. 选择是否“详细调整默认参数”（可跳过）
5. 运行并实时输出进度、成功/失败统计
6. 自动写入日志、报告、成功 token 与冷却名单

### 参数说明

交互会提示可修改参数，空回车使用默认值。关键参数：

- `workers`: 并发账号数。越大越快，但也更容易触发风控/代理拥塞。
- `otp_timeout`: OTP 等待秒数（默认 60）。超时会判为失败并进入冷却。
- `stagger`: 启动间隔秒数，用于错峰请求，降低集中峰值。
- `cooldown_hours`: 非 OTP 失败的冷却时长（小时）。
- `cooldown_otp_hours`: OTP 失败的冷却时长（小时）。
- `limit`: 单轮执行账号数限制，`0` 表示不限。
- `console_verbose`: 控制台是否输出详细日志。
- `console_view`: 控制台视图，`channels` 为通道视图，`single` 为单行进度。

### 任务恢复 / 忽略流程

#### 继续未完成任务

再次运行 `run.py` 时会列出未完成任务，选择即可继续，无需原始 `registered_accounts.txt`。

#### 手动忽略

当明确无需再尝试某账号时，可以在交互中选择“忽略账号”，系统会：
- 标记状态为 `ignored`
- 记录忽略时间
- 在报告中单独统计忽略列表

**完成判定**：`success + ignored` 全覆盖才算完成。

### 回合结束操作

每轮执行后会提示操作选项：
- 继续跑一轮
- 标记忽略
- 忽略冷却跑一轮（高风险，可能触发风控/限流）
- 退出

### 输入文件格式

每行一个账号，格式：
```
email----chatgpt_password----email_pwd----oauth=ok
```

- 兼容无第 4 段的格式：`email----chatgpt_password----email_pwd`
- 若显式包含 `oauth=fail` 则会跳过

### 输出结构

每个任务一个目录：

```
results/<任务名>/
  task.json
  accounts.jsonl
  status.json
  cooldown.txt
  success.txt
  logs/
    run_<run_label>.log
    detail_<run_label>.log
    detail_<run_label>/<email>.log
  reports/
    run_<run_label>.md
    run_<run_label>.json
    failed_<run_label>.txt
    pending_<run_label>.txt
    ignored_<run_label>.txt
    index.md
  success_tokens/
    <email>.json
```

### 完成条件

- **严格“全部成功才算完成”**
- 支持手动标记 `ignored`，成功 + 忽略 视为完成

### 故障排查

#### 1. 代理连不通
- 若 `config.json` 中代理为 `auto`，会自动读取环境变量代理
- 若容器内无法访问代理端口，需在沙箱外执行或使用可达代理
- 可以先在同一环境执行 `curl -L www.google.com` 验证网络通路

#### 2. OTP 失败或超时
- `otp-timeout` 可适当缩短，避免长时间卡住
- 报告中会统计 `otp_invalid` / `wrong_email_otp` 等原因
- 建议先跑少量账号验证 OTP 稳定性

#### 3. 反复 invalid_state
- 通常是 OAuth 流程不完整或被风控
- 建议拉长 `launch-interval`，并降低并发
- 查看 `logs/detail_<run_label>/` 的单账号日志定位具体步骤

#### 4. 任务中断或异常退出
- 重新运行 `run.py` 选择未完成任务即可续跑
- 结果、状态均保存在任务目录，不依赖原始输入文件

### 常见问题

#### 1. 代理连不通怎么办？
- 默认使用 `config.json` 的代理设置（`auto` 会读取环境变量）
- 若需要手动选择代理，可在启动时选择“详细调整”
- 若容器内无法访问代理端口，需在沙箱外执行

#### 2. 失败原因如何解读？
- 控制台与报告中会输出失败原因分布与建议
- 详细日志可在 `logs/detail_<run_label>/` 查看单账号过程

#### 3. 如何继续未完成任务？
- 再次运行 `run.py` 时会列出未完成任务供选择

### 示例

启动并运行：

```bash
python /root/OAuthReforge/run.py
```

报告路径示例：

```
results/registered_accounts-260312-161810/reports/run_20260312_162501.md
```

### 常见失败原因对照表

| 失败原因 | 可能含义 | 建议处理 |
| --- | --- | --- |
| `invalid_state` | OAuth 流程未完整或被风控拦截 | 降低并发、增加启动间隔；必要时重跑 |
| `otp_invalid` | OTP 码错误或过期 | 确认 OTP 来源正确；缩短 `otp_timeout` |
| `wrong_email_otp` | 邮箱 OTP 取错或匹配错误 | 检查邮箱与 OTP 对应关系 |
| `otp_not_found` | 未收到验证码 | 检查邮箱 token 与代理连通性 |
| `rate_limit` | 触发限流 | 降低并发、拉大 `stagger` |
| `duckmail_token_status=401` | DuckMail 授权失败 | 检查 `DUCKMAIL_BEARER` |
| `duckmail_token_exception` | DuckMail 请求异常 | 检查代理与网络 |
| `authorize_bootstrap_failed` | OAuth 初始化失败 | 检查代理/风控 |
| `authorize_continue_failed` | 邮箱提交失败 | 检查代理/风控 |
| `oauth_authorize_forbidden` | OAuth 被拒绝 | 更换代理或等待冷却 |

### 参数推荐组合

#### 稳定优先（低并发）
- `workers`: 3
- `otp_timeout`: 60
- `stagger`: 2
- `cooldown_hours`: 6
- `cooldown_otp_hours`: 1

#### 平衡模式（默认建议）
- `workers`: 5
- `otp_timeout`: 60
- `stagger`: 1
- `cooldown_hours`: 6
- `cooldown_otp_hours`: 1

#### 速度优先（高并发）
- `workers`: 8
- `otp_timeout`: 60
- `stagger`: 0.5
- `cooldown_hours`: 6
- `cooldown_otp_hours`: 1

> 提示：并发越高越容易触发风控或代理拥塞。建议先用少量账号验证配置，再扩大规模。

### 安全提示

- `DUCKMAIL_BEARER` 建议通过环境变量或运行时输入，不写入文件
- 结果目录包含 token JSON，请注意权限与保密

## English

A CLI tool to refresh Codex OAuth tokens for DuckMail accounts. **Only `registered_accounts.txt` is required**. All states and outputs are written into the task directory, with resumable runs and manual ignore support.

### Quick Start

```bash
python /root/OAuthReforge/run.py
```

### Dependencies

- Required: `curl_cffi`
- Install with: `uv add curl_cffi`
- Or: `pip install curl_cffi`

Interactive prompts include:
- Path to `registered_accounts.txt` (default: current directory)
- Concurrency level
- Whether to “adjust defaults in detail” (default: no)
- Prompt for `DUCKMAIL_BEARER` only if not configured
- Proxy/OTP/cooldown prompts only when “adjust defaults in detail” is enabled

### Optional Config

You can place a `config.json` in the project directory to reduce prompts. The tool also runs without it.

Copy from `config.example.json` and update as needed:

```json
{
  "defaults": {
    "workers": 5,
    "otp_timeout": 60,
    "stagger": 0.8,
    "cooldown_hours": 6,
    "cooldown_otp_hours": 1,
    "limit": 0,
    "console_verbose": false,
    "console_view": "channels"
  },
  "runtime": {
    "proxy": "auto",
    "duckmail_bearer": "",
    "duckmail_api_base": "https://api.duckmail.sbs"
  }
}
```

Priority order:
- **Run parameters**: task history > `config.json` > built-in defaults
- **`DUCKMAIL_BEARER`**: environment variable > `config.json` > runtime input
- **Proxy**: `auto` uses environment proxies; empty string disables proxy

### Run Flow

1. Choose “new task” or “resume unfinished task”
2. (New task) Provide `registered_accounts.txt` and parse accounts
3. Set concurrency
4. Choose whether to adjust defaults in detail (optional)
5. Run and stream progress plus success/failure stats
6. Write logs, reports, success tokens, and cooldown lists

### Parameters

Prompts accept empty input to use defaults. Key parameters:

- `workers`: concurrency. Higher is faster but increases risk of throttling/proxy congestion.
- `otp_timeout`: OTP wait seconds (default 60). Timeout is treated as failure and enters cooldown.
- `stagger`: start interval seconds to avoid request bursts.
- `cooldown_hours`: cooldown hours for non-OTP failures.
- `cooldown_otp_hours`: cooldown hours for OTP failures.
- `limit`: per-round limit, `0` means no limit.
- `console_verbose`: verbose logs to console.
- `console_view`: console mode, `channels` for per-worker channels, `single` for one-line progress.

### Resume / Ignore

#### Resume Unfinished Task

Running `run.py` again lists unfinished tasks and allows you to continue without the original input file.

#### Manual Ignore

If you no longer want to retry an account, choose “ignore account” in the prompt. The system will:
- Mark status as `ignored`
- Record ignore time
- Include ignored accounts in reports

**Completion rule**: all accounts are complete only when `success + ignored` covers all.

### End-of-Round Actions

At the end of each round, you can choose:
- Run another round
- Mark ignored accounts
- Run another round ignoring cooldown (high risk)
- Exit

### Input Format

One account per line:
```
email----chatgpt_password----email_pwd----oauth=ok
```

- Format without the 4th segment is supported: `email----chatgpt_password----email_pwd`
- If it explicitly contains `oauth=fail`, it will be skipped

### Output Layout

Each task has its own directory:

```
results/<task-name>/
  task.json
  accounts.jsonl
  status.json
  cooldown.txt
  success.txt
  logs/
    run_<run_label>.log
    detail_<run_label>.log
    detail_<run_label>/<email>.log
  reports/
    run_<run_label>.md
    run_<run_label>.json
    failed_<run_label>.txt
    pending_<run_label>.txt
    ignored_<run_label>.txt
    index.md
  success_tokens/
    <email>.json
```

### Completion

- **Strict: all accounts must be successful to be completed**
- `ignored` counts as complete along with `success`

### Troubleshooting

#### 1. Proxy is unreachable
- If `proxy` is `auto`, environment proxy variables are used
- If the container cannot reach the proxy port, run outside the sandbox or use a reachable proxy
- You can verify network by running `curl -L www.google.com` in the same environment

#### 2. OTP failures or timeouts
- Reduce `otp_timeout` to avoid long stalls
- Reports include `otp_invalid` / `wrong_email_otp` breakdowns
- Try a small batch first to validate OTP stability

#### 3. Repeated `invalid_state`
- Usually indicates an incomplete OAuth flow or anti-abuse blocking
- Increase `stagger` and reduce concurrency
- Inspect per-account logs in `logs/detail_<run_label>/`

#### 4. Interrupted runs
- Run `run.py` again to resume unfinished tasks
- Results and states are saved in the task directory

### FAQ

#### 1. What if the proxy is not reachable?
- By default it uses `config.json` proxy settings (`auto` reads environment variables)
- Choose “adjust defaults in detail” to set a proxy manually
- If the container cannot reach the proxy port, run outside the sandbox

#### 2. How do I interpret failure reasons?
- Console and report include failure breakdown and suggestions
- Check per-account logs in `logs/detail_<run_label>/`

#### 3. How do I resume unfinished tasks?
- Rerun `run.py` and select an unfinished task

### Example

Run:

```bash
python /root/OAuthReforge/run.py
```

Report path example:

```
results/registered_accounts-260312-161810/reports/run_20260312_162501.md
```

### Failure Reasons

| Reason | Meaning | Suggested Action |
| --- | --- | --- |
| `invalid_state` | OAuth flow incomplete or blocked | Reduce concurrency, increase stagger, retry later |
| `otp_invalid` | OTP code wrong or expired | Verify OTP source, shorten `otp_timeout` |
| `wrong_email_otp` | OTP mismatch | Ensure OTP matches mailbox | 
| `otp_not_found` | No OTP received | Check mailbox token and proxy connectivity |
| `rate_limit` | Throttled | Reduce concurrency, increase stagger |
| `duckmail_token_status=401` | DuckMail auth failed | Check `DUCKMAIL_BEARER` |
| `duckmail_token_exception` | DuckMail request error | Check proxy and network |
| `authorize_bootstrap_failed` | OAuth bootstrap failed | Check proxy / anti-abuse | 
| `authorize_continue_failed` | Email submit failed | Check proxy / anti-abuse |
| `oauth_authorize_forbidden` | OAuth forbidden | Switch proxy or wait for cooldown |

### Recommended Presets

#### Stability First (Low Concurrency)
- `workers`: 3
- `otp_timeout`: 60
- `stagger`: 2
- `cooldown_hours`: 6
- `cooldown_otp_hours`: 1

#### Balanced (Default)
- `workers`: 5
- `otp_timeout`: 60
- `stagger`: 1
- `cooldown_hours`: 6
- `cooldown_otp_hours`: 1

#### Speed First (High Concurrency)
- `workers`: 8
- `otp_timeout`: 60
- `stagger`: 0.5
- `cooldown_hours`: 6
- `cooldown_otp_hours`: 1

> Tip: higher concurrency increases the risk of throttling or proxy congestion. Validate with a small batch first.

### Security Notes

- Prefer providing `DUCKMAIL_BEARER` via environment variables or runtime input rather than files
- The results directory contains token JSON files; protect access and permissions
