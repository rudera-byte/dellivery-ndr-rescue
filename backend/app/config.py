"""Application configuration with safe defaults and versioned secret handling."""
from __future__ import annotations

import base64
import hashlib
import os
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Dellivery NDR Rescue"
    database_url: str = "sqlite+aiosqlite:///./data/ndr_rescue.db"
    public_base_url: str = "http://localhost:8000"

    # TMS sandbox
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_api_key: str = ""
    tms_rate_limit_rpm: int = 30
    inline_deadline_ms: int = 20000

    # Eval hooks (fail-closed 404 unless explicitly enabled)
    enable_eval_hooks: bool = False
    eval_rate_limit_per_ip: int = 120
    eval_max_convs_per_tenant: int = 500
    eval_max_turns_per_conv: int = 25

    # Ops console auth
    ops_demo_user: str = "ops@dellivery.in"
    ops_demo_pass: str = "dellivery-ops-2026"
    session_secret: str = "dellivery-session-secret-dev-change-in-prod"

    # Crypto (versioned peppers & KEKs)
    key_hash_pepper_version: str = "v1"
    key_hash_pepper_v1: str = "dellivery-key-pepper-v1-default"
    phone_pepper_version: str = "v1"
    phone_pepper_v1: str = "dellivery-phone-pepper-v1-default"
    kek_version: str = "v1"
    kek_v1_b64: str = ""

    # LLM providers
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    llm_model: str = "gemini-2.5-flash"
    llm_enabled: bool = True

    # Pincode cache TTLs
    pincode_cache_ttl_seconds: int = 86400
    pincode_neg_cache_ttl_seconds: int = 600

    # Retry & scheduling
    retry_replay_window_seconds: int = 120
    t_active_init_seconds: int = 900
    confirm_get_cap_per_sweep: int = 10
    rho_target: float = 0.45
    kappa_inr_per_call: float = 2.00

    # Unit economics (INR)
    channel_cost_inr: float = 0.80
    voice_cost_per_min_inr: float = 2.50
    ops_cost_per_takeover_inr: float = 18.00
    rto_cost_inr: float = 175.00
    attempt_cost_inr: float = 50.00
    assumed_p_deliver: float = 0.70

    # Optional Twilio & webhooks
    twilio_auth_token: str = ""
    webhook_secret: str = "dellivery-webhook-secret-dev"

    def get_key_peppers(self) -> dict[str, str]:
        peppers = {self.key_hash_pepper_version: self.key_hash_pepper_v1}
        for k, v in os.environ.items():
            if k.startswith("KEY_HASH_PEPPER_") and v:
                ver = k.replace("KEY_HASH_PEPPER_", "").lower()
                peppers[ver] = v
        return peppers

    def get_phone_peppers(self) -> dict[str, str]:
        peppers = {self.phone_pepper_version: self.phone_pepper_v1}
        for k, v in os.environ.items():
            if k.startswith("PHONE_PEPPER_") and v:
                ver = k.replace("PHONE_PEPPER_", "").lower()
                peppers[ver] = v
        return peppers

    def get_keks(self) -> dict[str, bytes]:
        keks: dict[str, bytes] = {}
        if self.kek_v1_b64:
            keks["v1"] = base64.b64decode(self.kek_v1_b64)
        else:
            # Deterministic 32-byte key derived from session_secret for zero-config demo boots
            keks["v1"] = hashlib.sha256(f"kek-v1:{self.session_secret}".encode()).digest()
        for k, v in os.environ.items():
            if k.startswith("KEK_") and k.endswith("_B64") and v:
                ver = k[4:-4].lower()
                keks[ver] = base64.b64decode(v)
        return keks

    def normalize_database_url(self) -> str:
        url = self.database_url
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+asyncpg://", 1)
        if url.startswith("postgresql://") and "+asyncpg" not in url:
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
