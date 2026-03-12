# -*- coding: utf-8 -*-

DEFAULT_WORKERS = 5
DEFAULT_OTP_TIMEOUT = 60
DEFAULT_STAGGER = 0.8
DEFAULT_COOLDOWN_HOURS = 6.0
DEFAULT_COOLDOWN_OTP_HOURS = 1.0

DEFAULT_DUCKMAIL_API_BASE = "https://api.duckmail.sbs"

OAUTH_ISSUER = "https://auth.openai.com"
OAUTH_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
OAUTH_REDIRECT_URI = "http://localhost:1455/auth/callback"

COOLDOWN_REASONS = {
    "invalid_auth_step",
    "rate_limit",
    "invalid_state",
    "authorize_bootstrap_failed",
    "authorize_continue_failed",
    "oauth_authorize_forbidden",
    "otp_failed",
    "otp_not_found",
    "wrong_email_otp",
    "otp_invalid",
    "max_check_attempts",
}

OTP_REASONS = {
    "otp_failed",
    "otp_not_found",
    "wrong_email_otp",
    "otp_invalid",
    "max_check_attempts",
}

BLACKLIST_REASONS = {
    "duckmail_token_status=401",
    "account_deleted",
}
