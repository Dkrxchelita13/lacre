
from __future__ import annotations

import enum
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import settings
from app.database import Base, UTCDateTime


# ============================================================
# Funciones auxiliares
# ============================================================

def utc_now() -> datetime:
    """Devuelve la fecha actual en UTC."""
    return datetime.now(timezone.utc)


def default_expiration() -> datetime:
    """Calcula la expiracion predeterminada de un trato."""
    return utc_now() + timedelta(
        hours=settings.DEFAULT_TTL_HOURS
    )


def generate_deal_id() -> str:
    """
    Genera un identificador aleatorio de 128 bits.

    La representacion hexadecimal ocupa 32 caracteres.
    No contiene informacion personal ni secuencial.
    """
    return secrets.token_hex(16)


# ============================================================
# Enumeraciones de dominio
# ============================================================

class DealMode(str, enum.Enum):
    DIGITAL_FILE = "DIGITAL_FILE"
    PHYSICAL_HANDOFF = "PHYSICAL_HANDOFF"


class DealStatus(str, enum.Enum):
    CREATED = "CREATED"
    PENDING_PAYMENT = "PENDING_PAYMENT"
    PAID = "PAID"
    DELIVERED = "DELIVERED"
    EXPIRED = "EXPIRED"


# ============================================================
# Modelo principal
# ============================================================

class Deal(Base):
    """
    Trato de entrega condicional de Lacre.

    Los secretos de autenticacion no se almacenan
    en texto plano.

    Los archivos originales permanecen fuera de la
    base de datos, cifrados dentro de la boveda privada.
    """

    __tablename__ = "deals"

    __table_args__ = (
        CheckConstraint(
            "amount_cents > 0",
            name="ck_deals_positive_amount",
        ),
        CheckConstraint(
            "currency = 'MXN'",
            name="ck_deals_currency_mxn",
        ),
        CheckConstraint(
            "pin_attempts >= 0",
            name="ck_deals_pin_attempts",
        ),
        CheckConstraint(
            "download_count >= 0",
            name="ck_deals_download_count",
        ),
        CheckConstraint(
            "max_downloads > 0",
            name="ck_deals_max_downloads",
        ),
        CheckConstraint(
            "download_count <= max_downloads",
            name="ck_deals_download_limit",
        ),
        CheckConstraint(
            "file_size_bytes IS NULL OR file_size_bytes > 0",
            name="ck_deals_file_size",
        ),
    )

    # ========================================================
    # Identidad y datos generales
    # ========================================================

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=generate_deal_id,
    )

    title: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    mode: Mapped[DealMode] = mapped_column(
        SAEnum(
            DealMode,
            name="deal_mode",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
        ),
        nullable=False,
    )

    status: Mapped[DealStatus] = mapped_column(
        SAEnum(
            DealStatus,
            name="deal_status",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
        ),
        default=DealStatus.CREATED,
        server_default=DealStatus.CREATED.value,
        index=True,
        nullable=False,
    )

    amount_cents: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        default="MXN",
        server_default="MXN",
        nullable=False,
    )

    seller_secret_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    # ========================================================
    # Boveda de archivos digitales
    # ========================================================

    file_uuid: Mapped[str | None] = mapped_column(
        String(36),
        nullable=True,
    )

    original_filename_display: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    file_mime: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    file_size_bytes: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    original_file_sha256: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    vault_nonce_b64: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
    )

    preview_filename: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    # ========================================================
    # Entrega fisica o prestacion de servicios
    # ========================================================

    handoff_note_enc_b64: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    handoff_note_nonce_b64: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
    )

    delivery_pin_hash: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    totp_secret_b64: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    # ========================================================
    # Controles contra abuso y descargas
    # ========================================================

    pin_attempts: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )

    pin_locked: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
        nullable=False,
    )

    download_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )

    max_downloads: Mapped[int] = mapped_column(
        Integer,
        default=3,
        server_default=text("3"),
        nullable=False,
    )

    files_purged: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
        nullable=False,
    )

    # ========================================================
    # Integracion de pagos
    # ========================================================

    pey_charge_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True,
    )

    pey_qr_payload: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    pey_payment_url: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # ========================================================
    # Fechas UTC
    # ========================================================

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=utc_now,
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=default_expiration,
        index=True,
        nullable=False,
    )

    paid_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )

    delivered_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )

    # ========================================================
    # Relaciones
    # ========================================================

    webhook_events: Mapped[list[WebhookEvent]] = relationship(
        back_populates="deal",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    audit_logs: Mapped[list[AuditLog]] = relationship(
        back_populates="deal",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="AuditLog.seq",
    )

    @property
    def amount_mxn(self) -> float:
        """
        Importe para presentacion.

        Las operaciones financieras y verificaciones de
        pago deben utilizar exclusivamente amount_cents.
        """
        return self.amount_cents / 100


# ============================================================
# Registro de webhooks
# ============================================================

class WebhookEvent(Base):
    """
    Registro de eventos recibidos del proveedor de pagos.

    Permite detectar reenvios y duplicados mediante
    identificadores unicos.

    No almacena el payload completo del webhook.
    """

    __tablename__ = "webhook_events"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    webhook_id: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
        index=True,
    )

    external_payment_id: Mapped[str | None] = mapped_column(
        String(128),
        unique=True,
        nullable=True,
        index=True,
    )

    deal_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey(
            "deals.id",
            ondelete="CASCADE",
        ),
        nullable=True,
        index=True,
    )

    event_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    payload_sha256: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    signature_valid: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )

    processed: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
        nullable=False,
    )

    received_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=utc_now,
        nullable=False,
    )

    deal: Mapped[Deal | None] = relationship(
        back_populates="webhook_events",
    )


# ============================================================
# Cadena de custodia criptografica
# ============================================================

class AuditLog(Base):
    """
    Evento de la cadena de custodia de Lacre.

    Cada evento contiene el hash del evento anterior
    y su propio hash criptografico.

    El servicio de auditoria sera responsable de calcular
    los hashes y asignar secuencias de manera atomica.
    """

    __tablename__ = "audit_logs"

    __table_args__ = (
        UniqueConstraint(
            "deal_id",
            "seq",
            name="uq_audit_deal_seq",
        ),
        CheckConstraint(
            "seq >= 1",
            name="ck_audit_positive_seq",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    seq: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    deal_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "deals.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    event_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    actor_role: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    payload_sha256: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    summary: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    created_at_utc: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    prev_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    event_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    deal: Mapped[Deal] = relationship(
        back_populates="audit_logs",
    )
