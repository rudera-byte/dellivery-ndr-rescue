"""Tenant resolution via immutable UUID tenant_id and versioned HMAC aliases."""
from __future__ import annotations

from sqlalchemy import select

from app.crypto import all_api_key_hashes, decrypt_value, encrypt_value, hash_api_key
from app.db import TenantKeyAlias, TenantSecret, get_session_factory, new_uuid


async def resolve_or_create_tenant(api_key: str, *, is_owned: bool = False, label: str = "eval-tenant") -> str:
    """Resolve raw TMS API key to immutable opaque UUID tenant_id using versioned HMAC aliases."""
    hashes = all_api_key_hashes(api_key)
    sf = get_session_factory()
    async with sf() as session:
        async with session.begin():
            alias = (
                await session.execute(
                    select(TenantKeyAlias).where(TenantKeyAlias.versioned_hmac.in_(hashes)).limit(1)
                )
            ).scalar_one_or_none()
            if alias is not None:
                tenant_id = alias.tenant_id
                sec = (
                    await session.execute(select(TenantSecret).where(TenantSecret.tenant_id == tenant_id))
                ).scalar_one_or_none()
                if sec is not None and not sec.enc_api_key:
                    sec.enc_api_key = encrypt_value(api_key, (tenant_id, "tms_api_key"))
                return tenant_id

            tenant_id = new_uuid()
            current_hmac = hash_api_key(api_key)
            session.add(TenantKeyAlias(versioned_hmac=current_hmac, tenant_id=tenant_id))
            session.add(
                TenantSecret(
                    tenant_id=tenant_id,
                    enc_api_key=encrypt_value(api_key, (tenant_id, "tms_api_key")),
                    is_owned=is_owned,
                    label=label,
                )
            )
            return tenant_id


async def load_tenant_api_key(tenant_id: str) -> str | None:
    sf = get_session_factory()
    async with sf() as session:
        sec = (
            await session.execute(select(TenantSecret).where(TenantSecret.tenant_id == tenant_id))
        ).scalar_one_or_none()
        if sec is None or not sec.enc_api_key:
            return None
        try:
            return decrypt_value(sec.enc_api_key, (tenant_id, "tms_api_key"))
        except Exception:
            return None
