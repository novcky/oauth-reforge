# OAuthReforge

[中文](README.md) | English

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
