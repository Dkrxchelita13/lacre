
"""
Lacre - Cadena de custodia criptografica.

Implementa:
- Timestamps UTC canonicos.
- Serializacion deterministica de evidencia.
- Hashes SHA-256 de payloads.
- Encadenamiento autenticado mediante HMAC-SHA256.
- Insercion transaccional de eventos.
- Verificacion de integridad forense.

La cadena es resistente a alteraciones realizadas sin
conocimiento de la clave forense.

No constituye por si sola un registro inmutable ni
detecta necesariamente la eliminacion de su extremo final.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import datetime, timezone
from typing import Any, Final

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AuditLog, Deal
from app.schemas import (
    AuditEventItem,
    ForensicsReportResponse,
)
from app.security.crypto import (
    constant_time_equals,
    derive_forensics_key,
    sha256_hex,
)


# ============================================================
# CONSTANTES
# ============================================================

GENESIS_HASH: Final[str] = "0" * 64

FORENSICS_VERSION: Final[int] = 1

SHA256_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[0-9a-f]{64}"
)

UTC_TIMESTAMP_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"\.[0-9]{6}Z"
)


# ============================================================
# VALIDACION DE CAMPOS
# ============================================================

def _validate_text_field(
    value: str,
    field_name: str,
    max_length: int,
    *,
    allow_empty: bool = False,
) -> None:
    """
    Valida campos antes de persistirlos.

    Evita depender de la tolerancia de SQLite respecto
    a longitudes VARCHAR.
    """
    if not isinstance(value, str):
        raise ValueError(
            f"Lacre: campo forense invalido: {field_name}."
        )

    if not allow_empty and not value.strip():
        raise ValueError(
            f"Lacre: campo forense requerido: {field_name}."
        )

    if len(value) > max_length:
        raise ValueError(
            f"Lacre: longitud forense invalida: {field_name}."
        )

    if "\x00" in value:
        raise ValueError(
            f"Lacre: contenido forense invalido: {field_name}."
        )

    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(
            f"Lacre: codificacion forense invalida: {field_name}."
        ) from None


def _validate_sha256(
    value: str,
    field_name: str,
) -> None:
    if (
        not isinstance(value, str)
        or SHA256_PATTERN.fullmatch(value) is None
    ):
        raise ValueError(
            f"Lacre: hash forense invalido: {field_name}."
        )


def _validate_canonical_timestamp(value: str) -> None:
    if (
        not isinstance(value, str)
        or UTC_TIMESTAMP_PATTERN.fullmatch(value) is None
    ):
        raise ValueError(
            "Lacre: timestamp forense no canonico."
        )

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )
    except ValueError:
        raise ValueError(
            "Lacre: timestamp forense invalido."
        ) from None

    if canonical_utc_timestamp(parsed) != value:
        raise ValueError(
            "Lacre: timestamp forense no canonico."
        )


# ============================================================
# REPRESENTACIONES CANONICAS
# ============================================================

def canonical_utc_timestamp(
    dt: datetime | None = None,
) -> str:
    """
    Devuelve ISO-8601 UTC con microsegundos y sufijo Z.

    Ejemplo:
        2026-12-13T05:10:00.123456Z

    Los datetime sin zona horaria se interpretan como UTC
    por compatibilidad con valores UTC recuperados
    mediante SQLite.
    """
    if dt is None:
        dt = datetime.now(timezone.utc)

    if not isinstance(dt, datetime):
        raise TypeError(
            "Lacre: fecha forense invalida."
        )

    if dt.tzinfo is None or dt.utcoffset() is None:
        dt = dt.replace(tzinfo=timezone.utc)

    utc_dt = dt.astimezone(timezone.utc)

    return utc_dt.isoformat(
        timespec="microseconds"
    ).replace("+00:00", "Z")


def _canonical_json_bytes(
    payload: dict[str, Any],
) -> bytes:
    """
    Serializacion deterministica de objetos JSON.

    Rechaza NaN e Infinity por no ser valores JSON
    interoperables.
    """
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def canonical_payload_sha256(
    payload: bytes | str | dict[str, Any] | None,
) -> str:
    """
    Calcula SHA-256 de una representacion deterministica.

    bytes:
        Hash de los bytes originales.

    str:
        Hash de su representacion UTF-8.

    dict:
        Hash de JSON canonico.

    None:
        Hash de la representacion binaria vacia.
    """
    if payload is None:
        data = b""

    elif isinstance(payload, bytes):
        data = payload

    elif isinstance(payload, str):
        data = payload.encode("utf-8")

    elif isinstance(payload, dict):
        data = _canonical_json_bytes(payload)

    else:
        raise TypeError(
            "Lacre: tipo de evidencia forense invalido."
        )

    return sha256_hex(data)


# ============================================================
# SELLADO CRIPTOGRAFICO DE EVENTOS
# ============================================================

def compute_event_hash(
    prev_hash: str,
    deal_id: str,
    seq: int,
    event_type: str,
    actor_role: str,
    payload_sha256: str,
    summary: str,
    created_at_utc: str,
) -> str:
    """
    Calcula el sello HMAC-SHA256 de un evento.

    Todos los campos relevantes quedan autenticados,
    incluyendo la secuencia y el enlace anterior.
    """
    _validate_sha256(
        prev_hash,
        "prev_hash",
    )

    _validate_sha256(
        payload_sha256,
        "payload_sha256",
    )

    _validate_text_field(
        deal_id,
        "deal_id",
        32,
    )

    _validate_text_field(
        event_type,
        "event_type",
        64,
    )

    _validate_text_field(
        actor_role,
        "actor_role",
        32,
    )

    _validate_text_field(
        summary,
        "summary",
        255,
    )

    _validate_text_field(
        created_at_utc,
        "created_at_utc",
        64,
    )

    _validate_canonical_timestamp(created_at_utc)

    if type(seq) is not int or seq < 1:
        raise ValueError(
            "Lacre: secuencia forense invalida."
        )

    record = {
        "version": FORENSICS_VERSION,
        "purpose": "audit-event",
        "prev_hash": prev_hash,
        "deal_id": deal_id,
        "seq": seq,
        "event_type": event_type,
        "actor_role": actor_role,
        "payload_sha256": payload_sha256,
        "summary": summary,
        "created_at_utc": created_at_utc,
    }

    canonical_record = _canonical_json_bytes(record)

    return hmac.new(
        derive_forensics_key(),
        canonical_record,
        hashlib.sha256,
    ).hexdigest()


# ============================================================
# INSERCION TRANSACCIONAL
# ============================================================

def _acquire_deal_audit_lock(
    db: Session,
    deal_id: str,
) -> None:
    """
    Serializa las escrituras forenses del mismo trato.

    PostgreSQL:
        UPDATE adquiere un bloqueo sobre la fila.

    SQLite:
        UPDATE adquiere el bloqueo de escritura de
        la transaccion.

    No cambia el identificador ni el estado del trato.

    El bloqueo se mantiene hasta commit o rollback
    del llamador.
    """
    statement = (
        update(Deal)
        .where(Deal.id == deal_id)
        .values(id=Deal.id)
        .execution_options(
            synchronize_session=False
        )
    )

    result = db.execute(statement)

    if result.rowcount != 1:
        raise ValueError(
            "Lacre: trato inexistente para auditoria."
        )


def append_audit_event(
    db: Session,
    *,
    deal_id: str,
    event_type: str,
    actor_role: str,
    summary: str,
    payload: bytes | str | dict[str, Any] | None = None,
    payload_sha256: str | None = None,
) -> AuditLog:
    """
    Agrega un evento autenticado a la cadena del trato.

    No ejecuta commit.

    El llamador es responsable de confirmar o revertir
    la transaccion completa.

    Si se proporciona payload_sha256, debe corresponder
    al hash del payload cuando ambos esten presentes.
    """
    _validate_text_field(
        deal_id,
        "deal_id",
        32,
    )

    _validate_text_field(
        event_type,
        "event_type",
        64,
    )

    _validate_text_field(
        actor_role,
        "actor_role",
        32,
    )

    _validate_text_field(
        summary,
        "summary",
        255,
    )

    if payload_sha256 is None:
        evidence_hash = canonical_payload_sha256(
            payload
        )
    else:
        _validate_sha256(
            payload_sha256,
            "payload_sha256",
        )

        if payload is not None:
            calculated_hash = canonical_payload_sha256(
                payload
            )

            if not constant_time_equals(
                calculated_hash,
                payload_sha256,
            ):
                raise ValueError(
                    "Lacre: hash de evidencia inconsistente."
                )

        evidence_hash = payload_sha256

    # Persiste cambios pendientes, incluyendo un posible
    # Deal nuevo, dentro de la transaccion actual.
    db.flush()

    # Serializa la asignacion de secuencias.
    _acquire_deal_audit_lock(
        db,
        deal_id,
    )

    statement = (
        select(AuditLog)
        .where(AuditLog.deal_id == deal_id)
        .order_by(AuditLog.seq.desc())
        .limit(1)
        .execution_options(
            populate_existing=True
        )
    )

    last_event = db.execute(
        statement
    ).scalar_one_or_none()

    if last_event is None:
        seq = 1
        prev_hash = GENESIS_HASH

    else:
        seq = last_event.seq + 1
        prev_hash = last_event.event_hash

        _validate_sha256(
            prev_hash,
            "prev_hash",
        )

    created_at_utc = canonical_utc_timestamp()

    event_hash = compute_event_hash(
        prev_hash=prev_hash,
        deal_id=deal_id,
        seq=seq,
        event_type=event_type,
        actor_role=actor_role,
        payload_sha256=evidence_hash,
        summary=summary,
        created_at_utc=created_at_utc,
    )

    audit_event = AuditLog(
        seq=seq,
        deal_id=deal_id,
        event_type=event_type,
        actor_role=actor_role,
        payload_sha256=evidence_hash,
        summary=summary,
        created_at_utc=created_at_utc,
        prev_hash=prev_hash,
        event_hash=event_hash,
    )

    db.add(audit_event)

    # Detecta restricciones e inconsistencias SQL
    # sin confirmar la transaccion del llamador.
    db.flush()

    return audit_event


# ============================================================
# VERIFICACION DE CADENA FORENSE
# ============================================================

def verify_deal_chain(
    db: Session,
    deal: Deal,
) -> ForensicsReportResponse:
    """
    Verifica todos los eventos persistidos del trato.

    Comprueba:
    - Secuencia estrictamente consecutiva.
    - Vinculacion al identificador del trato.
    - Enlace prev_hash.
    - Formato canonico de los campos.
    - Recalculo del sello HMAC-SHA256.

    Una cadena vacia se considera no verificable.
    """
    statement = (
        select(AuditLog)
        .where(AuditLog.deal_id == deal.id)
        .order_by(AuditLog.seq.asc())
        .execution_options(
            populate_existing=True
        )
    )

    audit_events = list(
        db.execute(statement).scalars().all()
    )

    chain_valid = True
    broken_at_seq: int | None = None

    expected_seq = 1
    expected_prev_hash = GENESIS_HASH

    if not audit_events:
        chain_valid = False
        broken_at_seq = 1

    for event in audit_events:
        if event.seq != expected_seq:
            chain_valid = False
            broken_at_seq = expected_seq
            break

        if not constant_time_equals(
            event.deal_id,
            deal.id,
        ):
            chain_valid = False
            broken_at_seq = expected_seq
            break

        if not constant_time_equals(
            event.prev_hash,
            expected_prev_hash,
        ):
            chain_valid = False
            broken_at_seq = expected_seq
            break

        try:
            _validate_sha256(
                event.event_hash,
                "event_hash",
            )

            recalculated_hash = compute_event_hash(
                prev_hash=event.prev_hash,
                deal_id=event.deal_id,
                seq=event.seq,
                event_type=event.event_type,
                actor_role=event.actor_role,
                payload_sha256=event.payload_sha256,
                summary=event.summary,
                created_at_utc=event.created_at_utc,
            )

        except (
            ValueError,
            TypeError,
            UnicodeError,
            OverflowError,
        ):
            chain_valid = False
            broken_at_seq = expected_seq
            break

        if not constant_time_equals(
            recalculated_hash,
            event.event_hash,
        ):
            chain_valid = False
            broken_at_seq = expected_seq
            break

        expected_prev_hash = event.event_hash
        expected_seq += 1

    event_items = [
        AuditEventItem.model_validate(
            event,
            from_attributes=True,
        )
        for event in audit_events
    ]

    return ForensicsReportResponse(
        issuer=settings.APP_NAME,
        deal_id=deal.id,
        chain_valid=chain_valid,
        broken_at_seq=broken_at_seq,
        original_file_sha256=deal.original_file_sha256,
        total_events=len(audit_events),
        verified_at_utc=canonical_utc_timestamp(),
        events=event_items,
    )


# ============================================================
# CONTRATO PUBLICO
# ============================================================

__all__ = [
    "GENESIS_HASH",
    "canonical_utc_timestamp",
    "canonical_payload_sha256",
    "compute_event_hash",
    "append_audit_event",
    "verify_deal_chain",
]
