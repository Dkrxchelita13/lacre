
"""
Lacre - Verificacion criptografica de webhooks.

Implementa el esquema HMAC-SHA256 de Standard Webhooks.

Encabezados:
    webhook-id
    webhook-timestamp
    webhook-signature

Mensaje firmado:
    webhook-id.webhook-timestamp.raw-body

La verificacion criptografica no sustituye:
- Deduplicacion persistente.
- Validacion del estado del pago.
- Validacion de monto y moneda.
- Correspondencia entre cobro y trato.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import re
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from app.security.crypto import sha256_hex


# ============================================================
# CONSTANTES
# ============================================================

DEFAULT_TOLERANCE_SECONDS: Final[int] = 300

HEADER_WEBHOOK_ID: Final[str] = "webhook-id"
HEADER_WEBHOOK_TIMESTAMP: Final[str] = "webhook-timestamp"
HEADER_WEBHOOK_SIGNATURE: Final[str] = "webhook-signature"

SIGNATURE_VERSION: Final[str] = "v1"

MAX_WEBHOOK_ID_LENGTH: Final[int] = 128
MAX_SIGNATURE_HEADER_LENGTH: Final[int] = 8192

WEBHOOK_ID_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[A-Za-z0-9_-]{1,128}"
)

TIMESTAMP_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[0-9]{1,20}"
)


# ============================================================
# EXCEPCIONES Y METADATOS
# ============================================================

class WebhookVerificationError(Exception):
    """Webhook no autentico, expirado o mal formado."""


@dataclass(frozen=True, slots=True)
class VerifiedWebhookMetadata:
    """
    Metadatos obtenidos despues de verificar la firma.

    No contiene el secreto ni el cuerpo original.
    """
    webhook_id: str
    timestamp: int
    payload_sha256: str


# ============================================================
# HELPERS INTERNOS
# ============================================================

def _normalize_headers(
    headers: Mapping[str, str],
) -> dict[str, str]:
    """
    Normaliza los nombres de encabezados sin alterar
    sus valores originales.

    Rechaza duplicados visibles de encabezados criticos.
    """
    normalized: dict[str, str] = {}

    critical_headers = {
        HEADER_WEBHOOK_ID,
        HEADER_WEBHOOK_TIMESTAMP,
        HEADER_WEBHOOK_SIGNATURE,
    }

    for key, value in headers.items():
        if not isinstance(key, str):
            raise WebhookVerificationError(
                "Lacre: encabezados de webhook invalidos."
            )

        normalized_key = key.lower()

        if normalized_key not in critical_headers:
            continue

        if not isinstance(value, str):
            raise WebhookVerificationError(
                "Lacre: encabezados de webhook invalidos."
            )

        if normalized_key in normalized:
            raise WebhookVerificationError(
                "Lacre: encabezados de webhook duplicados."
            )

        normalized[normalized_key] = value

    return normalized


def _decode_webhook_secret(secret: str) -> bytes:
    """
    Admite:
    - whsec_<base64>: secreto codificado.
    - Texto plano UTF-8: modo de compatibilidad.

    Un secreto whsec_ mal formado nunca se interpreta
    automaticamente como secreto plano.
    """
    if hasattr(secret, "get_secret_value"):
        secret = secret.get_secret_value()

    if not isinstance(secret, str) or not secret:
        raise WebhookVerificationError(
            "Lacre: secreto de webhook no configurado."
        )

    try:
        if secret.startswith("whsec_"):
            encoded_secret = secret[len("whsec_"):]

            if not encoded_secret:
                raise ValueError("Empty webhook secret")

            decoded_secret = base64.b64decode(
                encoded_secret.encode("ascii"),
                validate=True,
            )

            if not decoded_secret:
                raise ValueError("Empty webhook secret")

            return decoded_secret

        return secret.encode("utf-8")

    except (
        ValueError,
        UnicodeError,
        binascii.Error,
    ):
        raise WebhookVerificationError(
            "Lacre: configuracion de webhook invalida."
        ) from None


def _validate_webhook_id(webhook_id: str) -> None:
    if (
        not isinstance(webhook_id, str)
        or len(webhook_id) > MAX_WEBHOOK_ID_LENGTH
        or WEBHOOK_ID_PATTERN.fullmatch(webhook_id) is None
    ):
        raise WebhookVerificationError(
            "Lacre: identificador de webhook invalido."
        )


def _parse_timestamp(timestamp_text: str) -> int:
    if (
        not isinstance(timestamp_text, str)
        or TIMESTAMP_PATTERN.fullmatch(
            timestamp_text
        ) is None
    ):
        raise WebhookVerificationError(
            "Lacre: timestamp de webhook invalido."
        )

    return int(timestamp_text)


def _resolve_timestamp(now_ts: int | None) -> int:
    if now_ts is None:
        return int(time.time())

    if type(now_ts) is not int or now_ts < 0:
        raise WebhookVerificationError(
            "Lacre: referencia temporal invalida."
        )

    return now_ts


def _validate_tolerance(tolerance_seconds: int) -> None:
    if (
        type(tolerance_seconds) is not int
        or tolerance_seconds < 0
    ):
        raise WebhookVerificationError(
            "Lacre: tolerancia temporal invalida."
        )


def _build_signed_message(
    webhook_id: str,
    timestamp_text: str,
    raw_body: bytes,
) -> bytes:
    """
    Construye el mensaje firmado conservando exactamente
    los bytes originales del cuerpo HTTP.

    Valida UTF-8 sin normalizar ni reserializar JSON.
    """
    _validate_webhook_id(webhook_id)
    _parse_timestamp(timestamp_text)

    if not isinstance(raw_body, bytes):
        raise WebhookVerificationError(
            "Lacre: cuerpo de webhook invalido."
        )

    try:
        raw_body.decode("utf-8", errors="strict")

        prefix = (
            f"{webhook_id}.{timestamp_text}."
        ).encode("utf-8")

        return prefix + raw_body

    except UnicodeError:
        raise WebhookVerificationError(
            "Lacre: codificacion de webhook invalida."
        ) from None


def _compute_signature(
    message: bytes,
    secret_bytes: bytes,
) -> bytes:
    return hmac.new(
        secret_bytes,
        message,
        hashlib.sha256,
    ).digest()


# ============================================================
# VERIFICACION STANDARD WEBHOOKS
# ============================================================

def verify_standard_webhook(
    raw_body: bytes,
    headers: Mapping[str, str],
    secret: str,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
    now_ts: int | None = None,
) -> VerifiedWebhookMetadata:
    """
    Verifica un webhook mediante Standard Webhooks.

    Acepta multiples firmas v1 separadas por espacios,
    permitiendo rotacion de credenciales del proveedor.

    La firma se valida contra el cuerpo original y
    el timestamp exacto recibido en los encabezados.

    Raises:
        WebhookVerificationError:
            Firma invalida, timestamp fuera de ventana
            o formato incorrecto.
    """
    _validate_tolerance(tolerance_seconds)

    normalized = _normalize_headers(headers)

    webhook_id = normalized.get(HEADER_WEBHOOK_ID)
    timestamp_text = normalized.get(
        HEADER_WEBHOOK_TIMESTAMP
    )
    signature_header = normalized.get(
        HEADER_WEBHOOK_SIGNATURE
    )

    if (
        not webhook_id
        or not timestamp_text
        or not signature_header
    ):
        raise WebhookVerificationError(
            "Lacre: encabezados de webhook requeridos."
        )

    _validate_webhook_id(webhook_id)

    timestamp = _parse_timestamp(timestamp_text)
    current_timestamp = _resolve_timestamp(now_ts)

    if abs(current_timestamp - timestamp) > tolerance_seconds:
        raise WebhookVerificationError(
            "Lacre: webhook fuera de la ventana temporal."
        )

    if (
        len(signature_header)
        > MAX_SIGNATURE_HEADER_LENGTH
    ):
        raise WebhookVerificationError(
            "Lacre: encabezado de firma invalido."
        )

    secret_bytes = _decode_webhook_secret(secret)

    signed_message = _build_signed_message(
        webhook_id,
        timestamp_text,
        raw_body,
    )

    expected_signature = _compute_signature(
        signed_message,
        secret_bytes,
    )

    valid_signature = False

    for signature_entry in signature_header.split():
        version, separator, encoded_signature = (
            signature_entry.partition(",")
        )

        if (
            not separator
            or version != SIGNATURE_VERSION
            or not encoded_signature
        ):
            continue

        try:
            candidate_signature = base64.b64decode(
                encoded_signature.encode("ascii"),
                validate=True,
            )
        except (
            ValueError,
            UnicodeError,
            binascii.Error,
        ):
            continue

        if len(candidate_signature) != hashlib.sha256().digest_size:
            continue

        canonical_signature = base64.b64encode(
            candidate_signature
        ).decode("ascii")

        if canonical_signature != encoded_signature:
            continue

        signature_matches = hmac.compare_digest(
            candidate_signature,
            expected_signature,
        )

        valid_signature = (
            valid_signature | signature_matches
        )

    if not valid_signature:
        raise WebhookVerificationError(
            "Lacre: firma de webhook invalida."
        )

    return VerifiedWebhookMetadata(
        webhook_id=webhook_id,
        timestamp=timestamp,
        payload_sha256=sha256_hex(raw_body),
    )


# ============================================================
# FIRMA DE WEBHOOKS PARA PRUEBAS LOCALES
# ============================================================

def sign_standard_webhook(
    raw_body: bytes,
    secret: str,
    webhook_id: str | None = None,
    timestamp: int | None = None,
) -> dict[str, str]:
    """
    Genera encabezados Standard Webhooks para pruebas.

    Esta funcion no realiza peticiones HTTP, no modifica
    estados de pago y no crea endpoints de simulacion.

    Cualquier servicio que la utilice como simulador
    debe exigir ALLOW_LOCAL_SIMULATOR y rechazar
    explicitamente el entorno de produccion.
    """
    if webhook_id is None:
        webhook_id = (
            "msg_" + secrets.token_hex(16)
        )

    _validate_webhook_id(webhook_id)

    resolved_timestamp = _resolve_timestamp(timestamp)
    timestamp_text = str(resolved_timestamp)

    secret_bytes = _decode_webhook_secret(secret)

    message = _build_signed_message(
        webhook_id,
        timestamp_text,
        raw_body,
    )

    signature = _compute_signature(
        message,
        secret_bytes,
    )

    signature_b64 = base64.b64encode(
        signature
    ).decode("ascii")

    return {
        HEADER_WEBHOOK_ID: webhook_id,
        HEADER_WEBHOOK_TIMESTAMP: timestamp_text,
        HEADER_WEBHOOK_SIGNATURE: (
            f"{SIGNATURE_VERSION},{signature_b64}"
        ),
    }


# ============================================================
# CONTRATO PUBLICO
# ============================================================

__all__ = [
    "WebhookVerificationError",
    "VerifiedWebhookMetadata",
    "verify_standard_webhook",
    "sign_standard_webhook",
]
