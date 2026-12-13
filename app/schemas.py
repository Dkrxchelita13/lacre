
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
    model_serializer,
)

from app.models import DealMode, DealStatus


# ============================================================
# Tipos reutilizables
# ============================================================

DealId = Annotated[
    str,
    Field(
        min_length=32,
        max_length=32,
        pattern=r"^[0-9a-f]{32}$",
    ),
]

SHA256Hex = Annotated[
    str,
    Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-f]{64}$",
    ),
]

PositiveAmount = Annotated[
    float,
    Field(
        ge=0.01,
        allow_inf_nan=False,
    ),
]

NonNegativeInteger = Annotated[
    int,
    Field(ge=0),
]

PositiveInteger = Annotated[
    int,
    Field(ge=1),
]


# ============================================================
# Base comun de esquemas
# ============================================================

class LacreSchema(BaseModel):
    """
    Configuracion comun para los contratos de Lacre.

    Los campos no declarados no forman parte del
    contrato publico.
    """

    model_config = ConfigDict(
        from_attributes=True,
        strict=True,
        extra="forbid",
        validate_assignment=True,
        hide_input_in_errors=True,
        revalidate_instances="always",
    )


class UTCResponseSchema(LacreSchema):
    """
    Normaliza las fechas declaradas por los esquemas
    derivados a UTC.
    """

    @field_validator(
        "expires_at",
        "paid_at",
        "delivered_at",
        check_fields=False,
    )
    @classmethod
    def normalize_datetime(
        cls,
        value: datetime | None,
    ) -> datetime | None:

        if value is None:
            return None

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(
                "Lacre: se requiere una fecha "
                "con zona horaria."
            )

        return value.astimezone(timezone.utc)


# ============================================================
# Creacion de tratos
# ============================================================

class DealCreateResponse(UTCResponseSchema):
    """
    Respuesta exclusiva de creacion.

    seller_secret se entrega una sola vez y no debe
    incluirse en consultas posteriores.
    """

    deal_id: DealId

    buyer_url: str = Field(
        min_length=1,
        max_length=2048,
    )

    seller_url: str = Field(
        min_length=1,
        max_length=2048,
    )

    seller_secret: str = Field(
        min_length=16,
        max_length=256,
        repr=False,
    )

    status: DealStatus

    amount_mxn: PositiveAmount

    expires_at: datetime


# ============================================================
# Autenticacion del vendedor
# ============================================================

class SellerAuthRequest(LacreSchema):
    """
    Solicitud de autenticacion sin cuenta de usuario.
    """

    seller_secret: str = Field(
        min_length=16,
        max_length=256,
        repr=False,
    )


# ============================================================
# Campos de estado compartidos
# ============================================================

class DealStateView(UTCResponseSchema):
    """
    Informacion comun autorizada para las vistas
    del comprador y del vendedor.
    """

    id: DealId

    title: str = Field(
        min_length=1,
        max_length=120,
    )

    description: str | None = None

    mode: DealMode

    status: DealStatus

    amount_mxn: PositiveAmount

    currency: Literal["MXN"] = "MXN"

    original_file_sha256: SHA256Hex | None = None

    preview_url: str | None = Field(
        default=None,
        max_length=2048,
    )

    pey_qr_payload: str | None = None

    pey_payment_url: str | None = Field(
        default=None,
        max_length=2048,
    )

    expires_at: datetime

    paid_at: datetime | None = None

    delivered_at: datetime | None = None

    download_count: NonNegativeInteger = 0

    max_downloads: PositiveInteger = 3

    @model_validator(mode="after")
    def validate_download_limits(self) -> DealStateView:

        if self.download_count > self.max_downloads:
            raise ValueError(
                "Lacre: contador de descargas invalido."
            )

        return self


# ============================================================
# Vista publica del comprador
# ============================================================

class DealPublicView(DealStateView):
    """
    Vista publica segura de /d/{deal_id}.

    Los campos de entrega solo pueden exponerse
    mientras el trato se encuentre en estado PAID.
    """

    download_token: str | None = Field(
        default=None,
        max_length=4096,
        repr=False,
    )

    handoff_note: str | None = Field(
        default=None,
        repr=False,
    )

    dynamic_qr_token: str | None = Field(
        default=None,
        max_length=4096,
        repr=False,
    )

    dynamic_qr_expires_in: PositiveInteger | None = None

    @model_validator(mode="after")
    def enforce_conditional_delivery(self) -> DealPublicView:
        """
        Elimina los campos de entrega que no correspondan
        al estado o modalidad actual del trato.
        """

        if self.status != DealStatus.PAID:
            object.__setattr__(
                self,
                "download_token",
                None,
            )

            object.__setattr__(
                self,
                "handoff_note",
                None,
            )

            object.__setattr__(
                self,
                "dynamic_qr_token",
                None,
            )

            object.__setattr__(
                self,
                "dynamic_qr_expires_in",
                None,
            )

        elif self.mode == DealMode.DIGITAL_FILE:
            object.__setattr__(
                self,
                "handoff_note",
                None,
            )

            object.__setattr__(
                self,
                "dynamic_qr_token",
                None,
            )

            object.__setattr__(
                self,
                "dynamic_qr_expires_in",
                None,
            )

        elif self.mode == DealMode.PHYSICAL_HANDOFF:
            object.__setattr__(
                self,
                "download_token",
                None,
            )

        if self.dynamic_qr_token is None:
            object.__setattr__(
                self,
                "dynamic_qr_expires_in",
                None,
            )

        elif self.dynamic_qr_expires_in is None:
            raise ValueError(
                "Lacre: el QR dinamico requiere "
                "un tiempo de expiracion."
            )

        return self

    @model_serializer(mode="wrap")
    def serialize_public_view(self, handler):
        """
        Defensa adicional en la frontera de serializacion.

        Los campos de entrega no autorizados se omiten
        completamente del JSON.
        """

        data = handler(self)

        delivery_fields = (
            "download_token",
            "handoff_note",
            "dynamic_qr_token",
            "dynamic_qr_expires_in",
        )

        if self.status != DealStatus.PAID:
            for field_name in delivery_fields:
                data.pop(field_name, None)

        elif self.mode == DealMode.DIGITAL_FILE:
            data.pop("handoff_note", None)
            data.pop("dynamic_qr_token", None)
            data.pop("dynamic_qr_expires_in", None)

        elif self.mode == DealMode.PHYSICAL_HANDOFF:
            data.pop("download_token", None)

        for field_name in delivery_fields:
            if data.get(field_name) is None:
                data.pop(field_name, None)

        return data


# ============================================================
# Vista privada del vendedor
# ============================================================

class DealSellerView(DealStateView):
    """
    Vista autenticada de /v/{deal_id}.

    No hereda las credenciales de entrega del comprador.
    """

    pin_attempts: NonNegativeInteger = 0

    pin_locked: bool = False

    files_purged: bool = False

    pey_charge_id: str | None = Field(
        default=None,
        max_length=128,
    )


# ============================================================
# Verificacion de entrega fisica
# ============================================================

class VerifyHandoffRequest(LacreSchema):
    """
    Solicitud de verificacion por PIN o QR rotativo.

    Debe proporcionarse exactamente uno de los dos
    mecanismos de verificacion.
    """

    pin: str | None = Field(
        default=None,
        min_length=6,
        max_length=6,
        pattern=r"^[0-9]{6}$",
        repr=False,
    )

    qr_token: str | None = Field(
        default=None,
        min_length=1,
        max_length=4096,
        repr=False,
    )

    @model_validator(mode="after")
    def validate_verification_method(
        self,
    ) -> VerifyHandoffRequest:

        has_pin = self.pin is not None
        has_qr_token = self.qr_token is not None

        if has_pin == has_qr_token:
            raise ValueError(
                "Lacre: proporciona exactamente un PIN "
                "o un token QR."
            )

        return self


class VerifyHandoffResponse(UTCResponseSchema):
    """
    Resultado de una verificacion de entrega.
    """

    verified: bool

    status: DealStatus

    delivered_at: datetime | None = None

    message: str = Field(
        min_length=1,
        max_length=500,
    )


# ============================================================
# Eventos de auditoria
# ============================================================

class AuditEventItem(LacreSchema):
    """
    Representacion segura de un evento forense.

    No incluye credenciales, payloads originales,
    secretos criptograficos ni datos de autenticacion.
    """

    seq: PositiveInteger

    event_type: str = Field(
        min_length=1,
        max_length=64,
    )

    actor_role: str = Field(
        min_length=1,
        max_length=32,
    )

    payload_sha256: SHA256Hex

    summary: str = Field(
        min_length=1,
        max_length=255,
    )

    created_at_utc: str = Field(
        min_length=20,
        max_length=64,
    )

    prev_hash: SHA256Hex

    event_hash: SHA256Hex


# ============================================================
# Reporte forense
# ============================================================

class ForensicsReportResponse(LacreSchema):
    """
    Resultado de la verificacion de la cadena de custodia.

    El emisor identifica a Lacre como sistema generador
    del reporte, no como autoridad certificadora externa.
    """

    issuer: Literal["Lacre"] = "Lacre"

    deal_id: DealId

    chain_valid: bool

    broken_at_seq: PositiveInteger | None = None

    original_file_sha256: SHA256Hex | None = None

    total_events: NonNegativeInteger

    verified_at_utc: str = Field(
        min_length=20,
        max_length=64,
    )

    events: list[AuditEventItem]

    @model_validator(mode="after")
    def validate_report_consistency(
        self,
    ) -> ForensicsReportResponse:

        if self.total_events != len(self.events):
            raise ValueError(
                "Lacre: el total de eventos no coincide "
                "con el contenido del reporte."
            )

        if self.chain_valid and self.broken_at_seq is not None:
            raise ValueError(
                "Lacre: una cadena valida no puede "
                "contener una secuencia de ruptura."
            )

        return self
