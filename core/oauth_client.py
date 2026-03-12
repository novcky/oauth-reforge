# -*- coding: utf-8 -*-
import base64
import hashlib
import json
import os
import random
import re
import secrets
import string
import time
import uuid
from urllib.parse import urlencode, urlparse, parse_qs

try:
    from curl_cffi import requests as curl_requests
except Exception as e:  # pragma: no cover
    raise RuntimeError("缺少 curl_cffi 依赖，无法执行 OAuth 请求") from e

from .constants import OAUTH_ISSUER, OAUTH_CLIENT_ID, OAUTH_REDIRECT_URI

# 仅保留必要的 Chrome 指纹集合，避免过大
_CHROME_PROFILES = [
    {
        "major": 131, "impersonate": "chrome131",
        "build": 6778, "patch_range": (69, 205),
        "sec_ch_ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
    },
    {
        "major": 133, "impersonate": "chrome133a",
        "build": 6943, "patch_range": (33, 153),
        "sec_ch_ua": '"Not(A:Brand";v="99", "Google Chrome";v="133", "Chromium";v="133"',
    },
    {
        "major": 136, "impersonate": "chrome136",
        "build": 7103, "patch_range": (48, 175),
        "sec_ch_ua": '"Chromium";v="136", "Google Chrome";v="136", "Not.A/Brand";v="99"',
    },
    {
        "major": 142, "impersonate": "chrome142",
        "build": 7540, "patch_range": (30, 150),
        "sec_ch_ua": '"Chromium";v="142", "Google Chrome";v="142", "Not_A Brand";v="99"',
    },
]


def _random_chrome_version():
    profile = random.choice(_CHROME_PROFILES)
    major = profile["major"]
    build = profile["build"]
    patch = random.randint(*profile["patch_range"])
    full_ver = f"{major}.0.{build}.{patch}"
    ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        f"AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{full_ver} Safari/537.36"
    )
    return profile["impersonate"], major, full_ver, ua, profile["sec_ch_ua"]


def _make_trace_headers():
    trace_id = random.randint(10**17, 10**18 - 1)
    parent_id = random.randint(10**17, 10**18 - 1)
    tp = f"00-{uuid.uuid4().hex}-{format(parent_id, '016x')}-01"
    return {
        "traceparent": tp, "tracestate": "dd=s:1;o:rum",
        "x-datadog-origin": "rum", "x-datadog-sampling-priority": "1",
        "x-datadog-trace-id": str(trace_id), "x-datadog-parent-id": str(parent_id),
    }


def _generate_pkce():
    code_verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).rstrip(b"=").decode("ascii")
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return code_verifier, code_challenge


def _extract_code_from_url(url: str):
    if not url or "code=" not in url:
        return None
    try:
        return parse_qs(urlparse(url).query).get("code", [None])[0]
    except Exception:
        return None


def _normalize_bearer(token: str) -> str:
    if not token:
        return ""
    token = token.strip()
    if token.lower().startswith("bearer "):
        return token
    return f"Bearer {token}"


class SentinelTokenGenerator:
    """纯 Python 版本 sentinel token 生成器（PoW）"""

    MAX_ATTEMPTS = 500000
    ERROR_PREFIX = "wQ8Lk5FbGpA2NcR9dShT6gYjU7VxZ4D"

    def __init__(self, device_id=None, user_agent=None):
        self.device_id = device_id or str(uuid.uuid4())
        self.user_agent = user_agent or (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/145.0.0.0 Safari/537.36"
        )
        self.requirements_seed = str(random.random())
        self.sid = str(uuid.uuid4())

    @staticmethod
    def _fnv1a_32(text: str):
        h = 2166136261
        for ch in text:
            h ^= ord(ch)
            h = (h * 16777619) & 0xFFFFFFFF
        h ^= (h >> 16)
        h = (h * 2246822507) & 0xFFFFFFFF
        h ^= (h >> 13)
        h = (h * 3266489909) & 0xFFFFFFFF
        h ^= (h >> 16)
        h &= 0xFFFFFFFF
        return format(h, "08x")

    def _get_config(self):
        now_str = time.strftime(
            "%a %b %d %Y %H:%M:%S GMT+0000 (Coordinated Universal Time)",
            time.gmtime(),
        )
        perf_now = random.uniform(1000, 50000)
        time_origin = time.time() * 1000 - perf_now
        nav_prop = random.choice([
            "vendorSub", "productSub", "vendor", "maxTouchPoints",
            "scheduling", "userActivation", "doNotTrack", "geolocation",
            "connection", "plugins", "mimeTypes", "pdfViewerEnabled",
            "webkitTemporaryStorage", "webkitPersistentStorage",
            "hardwareConcurrency", "cookieEnabled", "credentials",
            "mediaDevices", "permissions", "locks", "ink",
        ])
        nav_val = f"{nav_prop}-undefined"

        return [
            "1920x1080",
            now_str,
            4294705152,
            random.random(),
            self.user_agent,
            "https://sentinel.openai.com/sentinel/20260124ceb8/sdk.js",
            None,
            0,
            False,
            [
                ["permissions", "geolocation", "false"],
                ["permissions", "notifications", "false"],
                ["permissions", "midi", "false"],
                ["permissions", "camera", "false"],
                ["permissions", "microphone", "false"],
                ["permissions", "speaker", "false"],
            ],
            [
                ["document.body.clientHeight", random.randint(740, 960)],
                ["document.body.clientWidth", random.randint(1200, 1600)],
                ["document.body.scrollHeight", random.randint(740, 960)],
                ["document.body.scrollWidth", random.randint(1200, 1600)],
            ],
            nav_val,
            int(time_origin),
            random.randint(32, 64),
            random.randint(3600, 4000),
            self.sid,
        ]

    def generate_token(self, seed: str, difficulty: str) -> str:
        try:
            difficulty_value = int(difficulty)
        except Exception:
            difficulty_value = 0

        config = self._get_config()
        prefix = self.ERROR_PREFIX
        base = json.dumps(config, separators=(",", ":"))

        for i in range(self.MAX_ATTEMPTS):
            candidate = f"{seed}{self.device_id}{base}{i}"
            hv = self._fnv1a_32(candidate)
            if difficulty_value <= 0 or hv.startswith("0" * difficulty_value):
                return f"{prefix}.{seed}.{base}.{i}.{hv}"

        return ""

    def generate_requirements_token(self) -> str:
        config = self._get_config()
        base = json.dumps(config, separators=(",", ":"))
        suffix = self._fnv1a_32(base)
        return f"{self.ERROR_PREFIX}.{self.requirements_seed}.{base}.0.{suffix}"


def build_sentinel_token(session, device_id, flow="authorize_continue", user_agent=None, sec_ch_ua=None, impersonate=None):
    try:
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": OAUTH_ISSUER,
            "Referer": f"{OAUTH_ISSUER}/log-in",
        }
        if user_agent:
            headers["User-Agent"] = user_agent
        if sec_ch_ua:
            headers.update({
                "sec-ch-ua": sec_ch_ua,
                "sec-ch-ua-mobile": "?0",
                "sec-ch-ua-platform": '"Windows"',
            })
        headers.update(_make_trace_headers())

        resp = session.post(
            "https://auth.openai.com/api/sentinel/requirements",
            headers=headers,
            json={"flow": flow, "device_id": device_id},
            timeout=30,
            impersonate=impersonate,
        )
        if resp.status_code != 200:
            return None

        data = resp.json() if resp.text else {}
        pow_data = data.get("pow") or {}
        generator = SentinelTokenGenerator(device_id=device_id, user_agent=user_agent)
        if pow_data.get("required") and pow_data.get("seed"):
            return generator.generate_token(
                seed=pow_data.get("seed"),
                difficulty=pow_data.get("difficulty", "0"),
            )
        return generator.generate_requirements_token()
    except Exception:
        return None


class OAuthClient:
    BASE = "https://chatgpt.com"
    AUTH = "https://auth.openai.com"

    def __init__(
        self,
        proxy: str = None,
        tag: str = "",
        duckmail_bearer: str = "",
        duckmail_api_base: str = "",
        logger=None,
        detail_key: str = "",
        progress_cb=None,
    ):
        self.tag = tag
        self.device_id = str(uuid.uuid4())
        self.auth_session_logging_id = str(uuid.uuid4())
        self.impersonate, self.chrome_major, self.chrome_full, self.ua, self.sec_ch_ua = _random_chrome_version()
        self.last_oauth_error_code = ""
        self.last_oauth_error_detail = ""

        self.duckmail_bearer = duckmail_bearer
        self.duckmail_api_base = duckmail_api_base
        self.logger = logger
        self.detail_key = detail_key
        self.progress_cb = progress_cb

        self.session = curl_requests.Session(impersonate=self.impersonate)
        self.proxy = proxy
        if self.proxy:
            self.session.proxies = {"http": self.proxy, "https": self.proxy}

        self.session.headers.update({
            "User-Agent": self.ua,
            "Accept-Language": random.choice([
                "en-US,en;q=0.9", "en-US,en;q=0.9,zh-CN;q=0.8",
                "en,en-US;q=0.9", "en-US,en;q=0.8",
            ]),
            "sec-ch-ua": self.sec_ch_ua, "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"', "sec-ch-ua-arch": '"x86"',
            "sec-ch-ua-bitness": '"64"',
            "sec-ch-ua-full-version": f'"{self.chrome_full}"',
            "sec-ch-ua-platform-version": f'"{random.randint(10, 15)}.0.0"',
        })

        self.session.cookies.set("oai-did", self.device_id, domain="chatgpt.com")
        self._callback_url = None

    def _set_oauth_error(self, code: str, detail: str = ""):
        self.last_oauth_error_code = code or ""
        self.last_oauth_error_detail = detail or ""

    def _print(self, msg):
        prefix = f"[{self.tag}] " if self.tag else ""
        line = f"{prefix}{msg}"
        if self.logger:
            if self.detail_key:
                self.logger.detail_for(self.detail_key, line)
            else:
                self.logger.detail(line)
        else:
            print(line)

    def _step(self, text: str):
        # 仅用于通道视图更新阶段，避免刷屏日志
        if not self.progress_cb:
            return
        try:
            self.progress_cb(text)
        except Exception:
            pass

    def _create_duckmail_session(self):
        session = curl_requests.Session()
        session.headers.update({
            "User-Agent": self.ua,
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        if self.proxy:
            session.proxies = {"http": self.proxy, "https": self.proxy}
        return session

    def get_mail_token(self, email: str, email_pwd: str):
        api_base = (self.duckmail_api_base or "").rstrip("/")
        session = self._create_duckmail_session()
        token_payload = {"address": email, "password": email_pwd}
        headers = {}
        bearer = _normalize_bearer(self.duckmail_bearer)
        if bearer:
            headers["Authorization"] = bearer
        try:
            token_res = session.post(
                f"{api_base}/token",
                json=token_payload,
                headers=headers or None,
                timeout=15,
                impersonate=self.impersonate,
            )
        except Exception as e:
            return None, f"duckmail_token_exception: {e}"

        if token_res.status_code != 200:
            return None, f"duckmail_token_status={token_res.status_code}"
        try:
            token_data = token_res.json()
        except Exception:
            return None, "duckmail_token_json_fail"
        mail_token = token_data.get("token")
        if not mail_token:
            return None, "duckmail_token_missing"
        return mail_token, None

    def _fetch_emails_duckmail(self, mail_token: str):
        try:
            api_base = (self.duckmail_api_base or "").rstrip("/")
            headers = {"Authorization": f"Bearer {mail_token}"}
            session = self._create_duckmail_session()
            res = session.get(
                f"{api_base}/messages",
                headers=headers,
                timeout=15,
                impersonate=self.impersonate,
            )
            if res.status_code == 200:
                data = res.json()
                return data.get("hydra:member") or data.get("member") or data.get("data") or []
            return []
        except Exception:
            return []

    def _fetch_email_detail_duckmail(self, mail_token: str, msg_id: str):
        try:
            api_base = (self.duckmail_api_base or "").rstrip("/")
            headers = {"Authorization": f"Bearer {mail_token}"}
            session = self._create_duckmail_session()

            if isinstance(msg_id, str) and msg_id.startswith("/messages/"):
                msg_id = msg_id.split("/")[-1]

            res = session.get(
                f"{api_base}/messages/{msg_id}",
                headers=headers,
                timeout=15,
                impersonate=self.impersonate,
            )
            if res.status_code == 200:
                return res.json()
        except Exception:
            pass
        return None

    def _extract_verification_code(self, email_content: str):
        if not email_content:
            return None
        patterns = [
            r"Verification code:?\s*(\d{6})",
            r"code is\s*(\d{6})",
            r"代码为[:：]?\s*(\d{6})",
            r"验证码[:：]?\s*(\d{6})",
            r">\s*(\d{6})\s*<",
            r"(?<![#&])\b(\d{6})\b",
        ]
        for pattern in patterns:
            matches = re.findall(pattern, email_content, re.IGNORECASE)
            for code in matches:
                if code == "177010":
                    continue
                return code
        return None

    def _oauth_allow_redirect_extract_code(self, url: str, referer: str = None):
        try:
            headers = {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Referer": referer or f"{OAUTH_ISSUER}/log-in",
                "Upgrade-Insecure-Requests": "1",
                "User-Agent": self.ua,
            }
            resp = self.session.get(
                url,
                headers=headers,
                allow_redirects=True,
                timeout=30,
                impersonate=self.impersonate,
            )
            final_url = str(resp.url)
            code = _extract_code_from_url(final_url)
            if code:
                return code
        except Exception:
            return None
        return None

    def _oauth_follow_for_code(self, start_url: str, referer: str = None, max_hops: int = 16):
        current = start_url
        hops = 0
        last_resp = None
        while current and hops < max_hops:
            hops += 1
            try:
                resp = self.session.get(
                    current,
                    headers={
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "Referer": referer or f"{OAUTH_ISSUER}/log-in",
                        "Upgrade-Insecure-Requests": "1",
                        "User-Agent": self.ua,
                    },
                    allow_redirects=False,
                    timeout=30,
                    impersonate=self.impersonate,
                )
                last_resp = resp
            except Exception as e:
                self._print(f"[OAuth] follow 请求异常: {e}")
                return None, None

            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("Location", "")
                if loc.startswith("/"):
                    loc = f"{OAUTH_ISSUER}{loc}"
                code = _extract_code_from_url(loc)
                if code:
                    return code, resp
                current = loc
                continue

            code = _extract_code_from_url(str(resp.url))
            if code:
                return code, resp
            break

        return None, last_resp

    def _oauth_submit_workspace_and_org(self, consent_url: str):
        consent_headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Referer": f"{OAUTH_ISSUER}/log-in/password",
            "Upgrade-Insecure-Requests": "1",
            "User-Agent": self.ua,
        }
        try:
            resp = self.session.get(
                consent_url,
                headers=consent_headers,
                allow_redirects=True,
                timeout=30,
                impersonate=self.impersonate,
            )
        except Exception as e:
            self._print(f"[OAuth] consent 加载异常: {e}")
            return None

        code = _extract_code_from_url(str(resp.url))
        if code:
            return code

        ws_next = None
        try:
            ws_data = resp.json() if resp.text else {}
        except Exception:
            ws_data = {}
        if isinstance(ws_data, dict):
            ws_next = ws_data.get("continue_url")
            ws_page = (ws_data.get("page") or {}).get("type", "")
            if ws_page:
                self._print(f"[OAuth] workspace/select page={ws_page} next={(ws_next or '-')[:140]}")

        if ws_next:
            if ws_next.startswith("/"):
                ws_next = f"{OAUTH_ISSUER}{ws_next}"
            code, _ = self._oauth_follow_for_code(ws_next, referer=consent_url)
            if not code:
                code = self._oauth_allow_redirect_extract_code(ws_next, referer=consent_url)
            return code

        return None

    def perform_codex_oauth_login_http(self, email: str, password: str, mail_token: str = None, otp_timeout: int = 120):
        self._print("[OAuth] 开始执行 Codex OAuth 纯协议流程...")
        self._set_oauth_error("")
        self._step("oauth 0/7 init")

        # 兼容两种 domain 形式，确保 auth 域也带 oai-did
        self.session.cookies.set("oai-did", self.device_id, domain=".auth.openai.com")
        self.session.cookies.set("oai-did", self.device_id, domain="auth.openai.com")

        code_verifier, code_challenge = _generate_pkce()
        state = secrets.token_urlsafe(24)

        authorize_params = {
            "response_type": "code",
            "client_id": OAUTH_CLIENT_ID,
            "redirect_uri": OAUTH_REDIRECT_URI,
            "scope": "openid profile email offline_access",
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
        authorize_url = f"{OAUTH_ISSUER}/oauth/authorize?{urlencode(authorize_params)}"

        def _oauth_json_headers(referer: str):
            h = {
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Origin": OAUTH_ISSUER,
                "Referer": referer,
                "User-Agent": self.ua,
                "oai-device-id": self.device_id,
            }
            h.update(_make_trace_headers())
            return h

        def _bootstrap_oauth_session():
            self._step("oauth 1/7 authorize")
            self._print("[OAuth] 1/7 GET /oauth/authorize")
            try:
                r = self.session.get(
                    authorize_url,
                    headers={
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "Referer": f"{self.BASE}/",
                        "Upgrade-Insecure-Requests": "1",
                        "User-Agent": self.ua,
                    },
                    allow_redirects=True,
                    timeout=30,
                    impersonate=self.impersonate,
                )
            except Exception as e:
                self._print(f"[OAuth] /oauth/authorize 异常: {e}")
                self._set_oauth_error("authorize_bootstrap_failed", str(e))
                return False, ""

            final_url = str(r.url)
            redirects = len(getattr(r, "history", []) or [])
            self._print(f"[OAuth] /oauth/authorize -> {r.status_code}, final={(final_url or '-')[:140]}, redirects={redirects}")

            has_login = any(getattr(c, "name", "") == "login_session" for c in self.session.cookies)
            self._print(f"[OAuth] login_session: {'已获取' if has_login else '未获取'}")
            if r.status_code == 403 and not has_login and not self.last_oauth_error_code:
                self._set_oauth_error("oauth_authorize_forbidden", final_url[:200])

            if not has_login:
                self._print("[OAuth] 未拿到 login_session，尝试访问 oauth2 auth 入口")
                oauth2_url = f"{OAUTH_ISSUER}/api/oauth/oauth2/auth"
                try:
                    r2 = self.session.get(
                        oauth2_url,
                        headers={
                            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                            "Referer": authorize_url,
                            "Upgrade-Insecure-Requests": "1",
                            "User-Agent": self.ua,
                        },
                        params=authorize_params,
                        allow_redirects=True,
                        timeout=30,
                        impersonate=self.impersonate,
                    )
                    final_url = str(r2.url)
                    redirects2 = len(getattr(r2, "history", []) or [])
                    self._print(f"[OAuth] /api/oauth/oauth2/auth -> {r2.status_code}, final={(final_url or '-')[:140]}, redirects={redirects2}")
                except Exception as e:
                    self._print(f"[OAuth] /api/oauth/oauth2/auth 异常: {e}")
                    self._set_oauth_error("authorize_bootstrap_failed", str(e))

                has_login = any(getattr(c, "name", "") == "login_session" for c in self.session.cookies)
                self._print(f"[OAuth] login_session(重试): {'已获取' if has_login else '未获取'}")

            return has_login, final_url

        def _post_authorize_continue(referer_url: str):
            sentinel_authorize = build_sentinel_token(
                self.session,
                self.device_id,
                flow="authorize_continue",
                user_agent=self.ua,
                sec_ch_ua=self.sec_ch_ua,
                impersonate=self.impersonate,
            )
            if not sentinel_authorize:
                self._print("[OAuth] authorize_continue 的 sentinel token 获取失败")
                self._set_oauth_error("sentinel_authorize_failed")
                return None

            headers_continue = _oauth_json_headers(referer_url)
            headers_continue["openai-sentinel-token"] = sentinel_authorize

            try:
                return self.session.post(
                    f"{OAUTH_ISSUER}/api/accounts/authorize/continue",
                    json={"username": {"kind": "email", "value": email}},
                    headers=headers_continue,
                    timeout=30,
                    allow_redirects=False,
                    impersonate=self.impersonate,
                )
            except Exception as e:
                self._print(f"[OAuth] authorize/continue 异常: {e}")
                self._set_oauth_error("authorize_continue_exception", str(e))
                return None

        has_login_session, authorize_final_url = _bootstrap_oauth_session()
        if not authorize_final_url:
            if not self.last_oauth_error_code:
                self._set_oauth_error("authorize_bootstrap_failed")
            return None

        continue_referer = authorize_final_url if authorize_final_url.startswith(OAUTH_ISSUER) else f"{OAUTH_ISSUER}/log-in"

        self._step("oauth 2/7 authorize_continue")
        self._print("[OAuth] 2/7 POST /api/accounts/authorize/continue")
        resp_continue = _post_authorize_continue(continue_referer)
        if resp_continue is None:
            return None

        self._print(f"[OAuth] /authorize/continue -> {resp_continue.status_code}")
        if resp_continue.status_code == 400 and "invalid_auth_step" in (resp_continue.text or ""):
            self._print("[OAuth] invalid_auth_step，重新 bootstrap 后重试一次")
            self._set_oauth_error("invalid_auth_step", resp_continue.text[:200])
            has_login_session, authorize_final_url = _bootstrap_oauth_session()
            if not authorize_final_url:
                return None
            continue_referer = authorize_final_url if authorize_final_url.startswith(OAUTH_ISSUER) else f"{OAUTH_ISSUER}/log-in"
            resp_continue = _post_authorize_continue(continue_referer)
            if resp_continue is None:
                return None
            self._print(f"[OAuth] /authorize/continue(重试) -> {resp_continue.status_code}")

        if resp_continue.status_code != 200:
            self._print(f"[OAuth] 邮箱提交失败: {resp_continue.text[:180]}")
            if resp_continue.status_code == 429 or "rate limit" in (resp_continue.text or "").lower():
                self._set_oauth_error("rate_limit", resp_continue.text[:200])
            elif "invalid_auth_step" in (resp_continue.text or ""):
                self._set_oauth_error("invalid_auth_step", resp_continue.text[:200])
            else:
                self._set_oauth_error("authorize_continue_failed", resp_continue.text[:200])
            return None

        try:
            continue_data = resp_continue.json()
        except Exception:
            self._print("[OAuth] authorize/continue 响应解析失败")
            self._set_oauth_error("authorize_continue_parse_failed")
            return None

        continue_url = continue_data.get("continue_url", "")
        page_type = (continue_data.get("page") or {}).get("type", "")
        self._print(f"[OAuth] continue page={page_type or '-'} next={(continue_url or '-')[:140]}")

        self._step("oauth 3/7 password_verify")
        self._print("[OAuth] 3/7 POST /api/accounts/password/verify")
        sentinel_pwd = build_sentinel_token(
            self.session,
            self.device_id,
            flow="password_verify",
            user_agent=self.ua,
            sec_ch_ua=self.sec_ch_ua,
            impersonate=self.impersonate,
        )
        if not sentinel_pwd:
            self._print("[OAuth] password_verify 的 sentinel token 获取失败")
            return None

        headers_verify = _oauth_json_headers(f"{OAUTH_ISSUER}/log-in/password")
        headers_verify["openai-sentinel-token"] = sentinel_pwd

        try:
            resp_verify = self.session.post(
                f"{OAUTH_ISSUER}/api/accounts/password/verify",
                json={"password": password},
                headers=headers_verify,
                timeout=30,
                allow_redirects=False,
                impersonate=self.impersonate,
            )
        except Exception as e:
            self._print(f"[OAuth] password/verify 异常: {e}")
            return None

        self._print(f"[OAuth] /password/verify -> {resp_verify.status_code}")
        if resp_verify.status_code != 200:
            self._print(f"[OAuth] 密码校验失败: {resp_verify.text[:180]}")
            self._set_oauth_error("password_verify_failed", resp_verify.text[:200])
            return None

        try:
            verify_data = resp_verify.json()
        except Exception:
            self._print("[OAuth] password/verify 响应解析失败")
            self._set_oauth_error("password_verify_parse_failed")
            return None

        continue_url = verify_data.get("continue_url", "") or continue_url
        page_type = (verify_data.get("page") or {}).get("type", "") or page_type
        self._print(f"[OAuth] verify page={page_type or '-'} next={(continue_url or '-')[:140]}")

        need_oauth_otp = (
            page_type == "email_otp_verification"
            or "email-verification" in (continue_url or "")
            or "email-otp" in (continue_url or "")
        )

        if need_oauth_otp:
            self._step("oauth 4/7 otp_wait")
            self._print("[OAuth] 4/7 检测到邮箱 OTP 验证")
            if not mail_token:
                self._print("[OAuth] OAuth 阶段需要邮箱 OTP，但未提供 mail_token")
                self._set_oauth_error("missing_mail_token")
                return None

            headers_otp = _oauth_json_headers(f"{OAUTH_ISSUER}/email-verification")
            tried_codes = set()
            otp_success = False
            last_otp_error = ""
            found_any_code = False
            # otp_timeout 过小会导致高概率失败，因此设置最小下限以避免误配置
            try:
                otp_timeout = int(otp_timeout)
            except Exception:
                otp_timeout = 120
            if otp_timeout < 30:
                otp_timeout = 30
            otp_deadline = time.time() + otp_timeout

            while time.time() < otp_deadline and not otp_success:
                messages = self._fetch_emails_duckmail(mail_token) or []
                candidate_codes = []

                for msg in messages[:12]:
                    msg_id = msg.get("id") or msg.get("@id")
                    if not msg_id:
                        continue
                    detail = self._fetch_email_detail_duckmail(mail_token, msg_id)
                    if not detail:
                        continue
                    content = detail.get("text") or detail.get("html") or ""
                    code = self._extract_verification_code(content)
                    if code and code not in tried_codes:
                        candidate_codes.append(code)

                if not candidate_codes:
                    elapsed = int(otp_timeout - max(0, otp_deadline - time.time()))
                    self._step(f"oauth 4/7 otp_wait {elapsed}/{otp_timeout}s")
                    self._print(f"[OAuth] OTP 等待中... ({elapsed}s/{otp_timeout}s)")
                    time.sleep(2)
                    continue
                found_any_code = True

                for otp_code in candidate_codes:
                    tried_codes.add(otp_code)
                    self._step("oauth 4/7 otp_try")
                    self._print(f"[OAuth] 尝试 OTP: {otp_code}")
                    try:
                        resp_otp = self.session.post(
                            f"{OAUTH_ISSUER}/api/accounts/email-otp/validate",
                            json={"code": otp_code},
                            headers=headers_otp,
                            timeout=30,
                            allow_redirects=False,
                            impersonate=self.impersonate,
                        )
                    except Exception as e:
                        self._print(f"[OAuth] email-otp/validate 异常: {e}")
                        continue

                    self._print(f"[OAuth] /email-otp/validate -> {resp_otp.status_code}")
                    if resp_otp.status_code != 200:
                        body_text = resp_otp.text or ""
                        self._print(f"[OAuth] OTP 无效，继续尝试下一条: {body_text[:160]}")
                        lowered = body_text.lower()
                        if resp_otp.status_code == 403 and "deleted or deactivated" in lowered:
                            last_otp_error = "account_deleted"
                        elif resp_otp.status_code == 409 and "invalid_state" in lowered:
                            last_otp_error = "invalid_state"
                        elif resp_otp.status_code == 401 and ("wrong_email_otp" in lowered or "wrong code" in lowered):
                            last_otp_error = "wrong_email_otp"
                        elif resp_otp.status_code == 400 and "too many" in lowered:
                            last_otp_error = "max_check_attempts"
                        else:
                            last_otp_error = "otp_invalid"
                        continue

                    try:
                        otp_data = resp_otp.json()
                    except Exception:
                        self._print("[OAuth] email-otp/validate 响应解析失败")
                        last_otp_error = "otp_invalid"
                        continue

                    continue_url = otp_data.get("continue_url", "") or continue_url
                    page_type = (otp_data.get("page") or {}).get("type", "") or page_type
                    self._print(f"[OAuth] OTP 验证通过 page={page_type or '-'} next={(continue_url or '-')[:140]}")
                    self._step("oauth 4/7 otp_ok")
                    otp_success = True
                    break

                if not otp_success:
                    time.sleep(2)

            if not otp_success:
                self._print(f"[OAuth] OAuth 阶段 OTP 验证失败，已尝试 {len(tried_codes)} 个验证码")
                if not found_any_code:
                    self._set_oauth_error("otp_not_found")
                elif last_otp_error:
                    self._set_oauth_error(last_otp_error)
                else:
                    self._set_oauth_error("otp_failed")
                return None

        code = None
        consent_url = continue_url
        if consent_url and consent_url.startswith("/"):
            consent_url = f"{OAUTH_ISSUER}{consent_url}"

        if not consent_url and "consent" in page_type:
            consent_url = f"{OAUTH_ISSUER}/sign-in-with-chatgpt/codex/consent"

        if consent_url:
            code = _extract_code_from_url(consent_url)

        if not code and consent_url:
            self._step("oauth 5/7 follow_code")
            self._print("[OAuth] 5/7 跟随 continue_url 提取 code")
            code, _ = self._oauth_follow_for_code(consent_url, referer=f"{OAUTH_ISSUER}/log-in/password")

        consent_hint = (
            ("consent" in (consent_url or ""))
            or ("sign-in-with-chatgpt" in (consent_url or ""))
            or ("workspace" in (consent_url or ""))
            or ("organization" in (consent_url or ""))
            or ("consent" in page_type)
            or ("organization" in page_type)
        )

        if not code and consent_hint:
            if not consent_url:
                consent_url = f"{OAUTH_ISSUER}/sign-in-with-chatgpt/codex/consent"
            self._step("oauth 6/7 workspace")
            self._print("[OAuth] 6/7 执行 workspace/org 选择")
            code = self._oauth_submit_workspace_and_org(consent_url)

        if not code:
            fallback_consent = f"{OAUTH_ISSUER}/sign-in-with-chatgpt/codex/consent"
            self._step("oauth 6/7 consent_retry")
            self._print("[OAuth] 6/7 回退 consent 路径重试")
            code = self._oauth_submit_workspace_and_org(fallback_consent)
            if not code:
                code, _ = self._oauth_follow_for_code(fallback_consent, referer=f"{OAUTH_ISSUER}/log-in/password")

        if not code:
            self._print("[OAuth] 未获取到 authorization code")
            self._set_oauth_error("missing_authorization_code")
            return None

        self._step("oauth 7/7 token_exchange")
        self._print("[OAuth] 7/7 POST /oauth/token")
        token_resp = self.session.post(
            f"{OAUTH_ISSUER}/oauth/token",
            headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": self.ua},
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": OAUTH_REDIRECT_URI,
                "client_id": OAUTH_CLIENT_ID,
                "code_verifier": code_verifier,
            },
            timeout=60,
            impersonate=self.impersonate,
        )
        self._print(f"[OAuth] /oauth/token -> {token_resp.status_code}")

        if token_resp.status_code != 200:
            self._print(f"[OAuth] token 交换失败: {token_resp.status_code} {token_resp.text[:200]}")
            if token_resp.status_code == 429 or "rate limit" in (token_resp.text or "").lower():
                self._set_oauth_error("rate_limit", token_resp.text[:200])
            else:
                self._set_oauth_error("token_exchange_failed", token_resp.text[:200])
            return None

        try:
            data = token_resp.json()
        except Exception:
            self._print("[OAuth] token 响应解析失败")
            self._set_oauth_error("token_json_failed")
            return None

        if not data.get("access_token"):
            self._print("[OAuth] token 响应缺少 access_token")
            self._set_oauth_error("token_missing_access_token")
            return None

        self._print("[OAuth] Codex Token 获取成功")
        self._step("oauth done")
        return data
