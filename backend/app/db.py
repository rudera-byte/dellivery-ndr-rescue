"""Persistent async SQLAlchemy schema supporting Postgres and persistent-volume SQLite (WAL)."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    text,
)
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class TenantKeyAlias(Base):
    __tablename__ = "tenant_key_aliases"
    versioned_hmac: Mapped[str] = mapped_column(String(128), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TenantSecret(Base):
    __tablename__ = "tenant_secrets"
    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    enc_api_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_owned: Mapped[bool] = mapped_column(Boolean, default=False)
    auth_failed: Mapped[bool] = mapped_column(Boolean, default=False)
    label: Mapped[str] = mapped_column(String(128), default="eval-tenant")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ShipmentState(Base):
    __tablename__ = "shipment_state"
    __table_args__ = (UniqueConstraint("tenant_id", "awb", name="uq_shipment_tenant_awb"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ndr_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    brand: Mapped[str] = mapped_column(String(128), default="Default")
    reason_code: Mapped[str] = mapped_column(String(64), default="CUSTOMER_NOT_REACHABLE")
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    payment_mode: Mapped[str] = mapped_column(String(16), default="COD")
    cod_amount: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="open")
    city: Mapped[str] = mapped_column(String(64), default="")
    pincode: Mapped[str] = mapped_column(String(16), default="")
    line1_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    name_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_blind_index: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    preferred_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    courier_remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_seq: Mapped[int] = mapped_column(Integer, default=0)
    last_payload_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    opt_out_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        Index(
            "uq_active_conversation_tenant_awb",
            "tenant_id",
            "awb",
            unique=True,
            sqlite_where=text("state NOT IN ('RESOLVED', 'OPTED_OUT', 'ESCALATED_OPS')"),
            postgresql_where=text("state NOT IN ('RESOLVED', 'OPTED_OUT', 'ESCALATED_OPS')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ndr_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    brand: Mapped[str] = mapped_column(String(128), default="Default")
    reason_code: Mapped[str] = mapped_column(String(64), default="CUSTOMER_NOT_REACHABLE")
    state: Mapped[str] = mapped_column(String(32), default="INIT", index=True)
    control_epoch: Mapped[int] = mapped_column(Integer, default=1)
    language: Mapped[str] = mapped_column(String(16), default="en")
    pending_intent: Mapped[str | None] = mapped_column(String(32), nullable=True)
    pending_slots_json: Mapped[str] = mapped_column(Text, default="{}")
    last_action: Mapped[str | None] = mapped_column(String(32), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_processed_turn_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    opt_out_turn_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reminder_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    voice_called: Mapped[bool] = mapped_column(Boolean, default=False)
    ops_escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    turn_count: Mapped[int] = mapped_column(Integer, default=0)
    is_eval: Mapped[bool] = mapped_column(Boolean, default=False)
    llm_cost_inr: Mapped[float] = mapped_column(Float, default=0.0)
    channel_cost_inr: Mapped[float] = mapped_column(Float, default=0.0)
    voice_cost_inr: Mapped[float] = mapped_column(Float, default=0.0)
    ops_cost_inr: Mapped[float] = mapped_column(Float, default=0.0)
    masked_address_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # customer | assistant | ops | system | voice
    rendered_text: Mapped[str] = mapped_column(Text, nullable=False)
    llm_safe_text: Mapped[str] = mapped_column(Text, nullable=False)
    tier: Mapped[str] = mapped_column(String(16), default="tier0")
    cost_inr: Mapped[float] = mapped_column(Float, default=0.0)
    llm_prompt_audit: Mapped[str | None] = mapped_column(Text, nullable=True)
    pii_leaked_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    fw_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OutboxIntent(Base):
    __tablename__ = "outbox_intents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "awb", "logical_decision_seq", name="uq_outbox_tenant_awb_seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    logical_decision_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, default=new_uuid)
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)  # reattempt|address|payment-mode|rto|opt-out
    endpoint: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    pending_reply_payload: Mapped[str] = mapped_column(Text, default="")
    control_epoch: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", index=True)
    # PENDING | IN_FLIGHT_AMBIGUOUS | COMMITTED | ABORTED_4XX | DLQ | CANCELLED_BY_OPTOUT | CANCELLED_BY_TAKEOVER | ABORTED_MANUAL | COMMITTED_MANUAL | DLQ_COMPLIANCE_OPTOUT
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PIIVaultEntry(Base):
    __tablename__ = "pii_vault"
    __table_args__ = (UniqueConstraint("conversation_id", "token", name="uq_vault_conv_token"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    token: Mapped[str] = mapped_column(String(128), nullable=False)
    slot_type: Mapped[str] = mapped_column(String(32), nullable=False)  # PHONE|LANDLINE|TOLLFREE|EMAIL|ADDR|LANDMARK|PIN|NAME
    enc_value: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PhoneSuppression(Base):
    __tablename__ = "phone_suppressions"
    __table_args__ = (UniqueConstraint("tenant_id", "phone_blind_index", name="uq_suppression_tenant_phone"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    phone_blind_index: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    source_awb: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PincodeCache(Base):
    __tablename__ = "pincode_cache"
    __table_args__ = (UniqueConstraint("tenant_id", "pincode", name="uq_pin_tenant_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    pincode: Mapped[str] = mapped_column(String(16), nullable=False)
    serviceable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    city: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cached_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TimelineEvent(Base):
    __tablename__ = "timeline_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BrandConfig(Base):
    __tablename__ = "brand_configs"
    brand: Mapped[str] = mapped_column(String(128), primary_key=True)
    tone: Mapped[str] = mapped_column(String(64), default="warm_concise")
    allowed_actions_json: Mapped[str] = mapped_column(
        Text, default='["reattempt","address_update","prepaid","rto"]'
    )
    languages_json: Mapped[str] = mapped_column(Text, default='["en","hi","hinglish","ta"]')
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class NDRCatalog(Base):
    __tablename__ = "ndr_catalog"
    __table_args__ = (UniqueConstraint("tenant_id", "ndr_id", name="uq_catalog_tenant_ndr"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ndr_id: Mapped[str] = mapped_column(String(64), nullable=False)
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    brand: Mapped[str] = mapped_column(String(128), default="Default")
    reason_code: Mapped[str] = mapped_column(String(64), default="CUSTOMER_NOT_REACHABLE")
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    cod_amount: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="open", index=True)
    preferred_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    city: Mapped[str] = mapped_column(String(64), default="")
    pincode: Mapped[str] = mapped_column(String(16), default="")
    outreach_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_sweep_id: Mapped[int] = mapped_column(Integer, default=0)
    absence_count: Mapped[int] = mapped_column(Integer, default=0)


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        url = get_settings().normalize_database_url()
        if url.startswith("sqlite"):
            db_path = url.split("///", 1)[-1]
            if db_path and db_path != ":memory:":
                Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            _engine = create_async_engine(url, echo=False, connect_args={"timeout": 30})

            @event.listens_for(_engine.sync_engine, "connect")
            def _set_sqlite_pragma(dbapi_conn, _conn_record):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL;")
                cur.execute("PRAGMA busy_timeout=5000;")
                cur.execute("PRAGMA foreign_keys=ON;")
                cur.close()
        else:
            _engine = create_async_engine(url, echo=False, pool_size=10, max_overflow=10)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


async def init_db() -> None:
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    # Also ensure local data dir exists
    os.makedirs("data", exist_ok=True)


async def reset_db_engine() -> None:
    """Used by tests when overriding DATABASE_URL."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
