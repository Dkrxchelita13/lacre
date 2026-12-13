
"""
Lacre - Autenticacion del vendedor.

Autenticacion sin cuentas de usuario mediante:
- Secretos aleatorios de alta entropia.
- HMAC-SHA256 vinculado al identificador del trato.
- Cookies temporales firmadas.
- Comparaciones en tiempo constante.

Los secretos originales nunca deben almacenarse en la
base de datos ni incluirse en URLs.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from typing import Final

from fastapi import HTTPException, Request, Response
from itsdangerous import BadData, URLSafeTimedSerializer

from app.config import settings
from app.models import Deal
from app.security.crypto import (
    constant_time_equals,
    derive_seller_key,
    sha256_hex,
)


# ============================================================
# CONSTANTES
# ============================================================

SELLER_SECRET_BYTES: Final[int] = 32
SELLER_SECRET_MIN_LENGTH: Final[int] = 16
SELLER_SECRET_MAX_LENGTH: Final[int] = 256

SELLER_SESSION_MAX_AGE: Final[int] = 86400
SELLER_SESSION_SALT: Final[str] = (
    "lacre-seller-session-v1"
)

SHA256_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[0-9a-f]{64}"
)

SELLER_AUTH_ERROR: Final[str] = (
    "Lacre: autenticacion de vendedor requerida o invalida."
)


# ============================================================
# HELPERS INTERNOS
# ============================================================

def _get_signing_secret() -> str:
    value = settings.SIGNING_SECRET_KEY

    if hasattr(value, "get_secret_value"):
        value = value.get_secret_value()

    if not isinstance(value, str) or not value:
        raise ValueError(
            "Lacre: secreto de firma no configurado."
        )

    return value


def _validate_deal_id(deal_id: str) -> None:
    if (
        not isinstance(deal_id, str)
        or not deal_id
        or len(deal_id) > 32
        or not deal_id.isascii()
        or not deal_id.isalnum()
    ):
        raise ValueError(
            "Lacre: identificador de trato invalido."
        )


def _validate_seller_hash(
    seller_secret_hash: str,
) -> None:
    if (
        not isinstance(seller_secret_hash, str)
        or SHA256_PATTERN.fullmatch(
            seller_secret_hash
        ) is None
    ):
        raise ValueError(
            "Lacre: credencial de vendedor invalida."
        )


def _seller_session_serializer() -> URLSafeTimedSerializer:
    """
    Serializador exclusivo para sesiones de vendedor.

    El salt evita reutilizar tokens de descarga como
    credenciales de autenticacion.
    """
    return URLSafeTimedSerializer(
        secret_key=_get_signing_secret(),
        salt=SELLER_SESSION_SALT,
        signer_kwargs={
            "key_derivation": "hmac",
            "digest_method": hashlib.sha256,
        },
    )


def _seller_hash_fingerprint(
    seller_secret_hash: str,
) -> str:
    """
    Genera una huella de la credencial persistente.

    No incluye el secreto original ni el HMAC almacenado
    directamente dentro de la cookie.
    """
    _validate_seller_hash(seller_secret_hash)

    return sha256_hex(
        b"Lacre/v1/seller-session/fingerprint:"
        + seller_secret_hash.encode("ascii")
    )


# ============================================================
# SECRETOS DE VENDEDOR
# ============================================================

def generate_seller_secret() -> str:
    """
    Genera una credencial de 256 bits de entropia.

    Debe mostrarse al vendedor una sola vez.
    """
    return secrets.token_urlsafe(SELLER_SECRET_BYTES)


def hash_seller_secret(
    deal_id: str,
    seller_secret: str,
) -> str:
    """
    Calcula HMAC-SHA256 del secreto vinculado al trato.

    Retorna exactamente 64 caracteres hexadecimales,
    compatibles con Deal.seller_secret_hash.
    """
    _validate_deal_id(deal_id)

    if (
        not isinstance(seller_secret, str)
        or not (
            SELLER_SECRET_MIN_LENGTH
            <= len(seller_secret)
            <= SELLER_SECRET_MAX_LENGTH
        )
    ):
        raise ValueError(
            "Lacre: credencial de vendedor invalida."
        )

    message = json.dumps(
        {
            "version": 1,
            "purpose": "seller-auth",
            "deal_id": deal_id,
            "seller_secret": seller_secret,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")

    return hmac.new(
        derive_seller_key(),
        message,
        hashlib.sha256,
    ).hexdigest()


def verify_seller_secret(
    deal_id: str,
    seller_secret: str,
    expected_hash: str,
) -> bool:
    """
    Verifica una credencial de vendedor.

    Nunca compara secretos directamente.
    """
    try:
        _validate_seller_hash(expected_hash)

        candidate_hash = hash_seller_secret(
            deal_id,
            seller_secret,
        )

        return constant_time_equals(
            candidate_hash,
            expected_hash,
        )

    except (
        ValueError,
        TypeError,
        UnicodeError,
    ):
        return False


# ============================================================
# SESIONES FIRMADAS
# ============================================================

def create_seller_session_cookie_value(
    deal_id: str,
    seller_secret_hash: str,
) -> str:
    """
    Emite una sesion firmada vinculada al trato y a la
    huella de la credencial persistente.

    El llamador debe autenticar al vendedor antes
    de emitir la sesion.
    """
    _validate_deal_id(deal_id)

    fingerprint = _seller_hash_fingerprint(
        seller_secret_hash
    )

    payload = {
        "version": 1,
        "purpose": "seller-session",
        "deal_id": deal_id,
        "credential_fingerprint": fingerprint,
    }

    return _seller_session_serializer().dumps(payload)


def verify_seller_session_cookie(
    cookie_value: str,
    expected_deal_id: str,
    expected_seller_hash: str,
    max_age_seconds: int = SELLER_SESSION_MAX_AGE,
) -> bool:
    """
    Verifica:
    - Firma criptografica.
    - Antiguedad de la sesion.
    - Proposito del token.
    - Identificador del trato.
    - Huella de la credencial actual.

    Cambiar seller_secret_hash invalida las sesiones
    emitidas con la credencial anterior.
    """
    try:
        _validate_deal_id(expected_deal_id)

        if (
            type(max_age_seconds) is not int
            or max_age_seconds <= 0
        ):
            return False

        if (
            not isinstance(cookie_value, str)
            or not 1 <= len(cookie_value) <= 4096
        ):
            return False

        expected_fingerprint = _seller_hash_fingerprint(
            expected_seller_hash
        )

        payload = _seller_session_serializer().loads(
            cookie_value,
            max_age=max_age_seconds,
        )

        if not isinstance(payload, dict):
            return False

        if payload.get("version") != 1:
            return False

        if payload.get("purpose") != "seller-session":
            return False

        valid_deal = constant_time_equals(
            payload.get("deal_id", ""),
            expected_deal_id,
        )

        valid_fingerprint = constant_time_equals(
            payload.get("credential_fingerprint", ""),
            expected_fingerprint,
        )

        return valid_deal and valid_fingerprint

    except (
        BadData,
        ValueError,
        TypeError,
        UnicodeError,
        OverflowError,
    ):
        return False


# ============================================================
# ADMINISTRACION DE COOKIES HTTP
# ============================================================

def set_seller_session_cookie(
    response: Response,
    deal_id: str,
    seller_secret_hash: str,
) -> None:
    """
    Configura una cookie de sesion de vendedor.

    HttpOnly:
        Evita acceso directo mediante JavaScript.

    Secure:
        Obligatorio en produccion.

    SameSite=Lax:
        Reduce solicitudes cross-site con credenciales.

    No establece Domain para conservar una cookie
    host-only.
    """
    cookie_value = create_seller_session_cookie_value(
        deal_id,
        seller_secret_hash,
    )

    response.set_cookie(
        key=settings.SELLER_COOKIE_NAME,
        value=cookie_value,
        max_age=SELLER_SESSION_MAX_AGE,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        path="/",
    )

    response.headers["Cache-Control"] = (
        "no-store, private"
    )


def clear_seller_session_cookie(
    response: Response,
) -> None:
    """
    Elimina la cookie utilizando los mismos atributos
    de alcance que durante su creacion.
    """
    response.delete_cookie(
        key=settings.SELLER_COOKIE_NAME,
        path="/",
        secure=settings.is_production,
        httponly=True,
        samesite="lax",
    )

    response.headers["Cache-Control"] = (
        "no-store, private"
    )


# ============================================================
# AUTORIZACION DE RUTAS PRIVADAS
# ============================================================

def require_seller_session(
    request: Request,
    deal: Deal,
) -> None:
    """
    Exige una sesion valida para el trato solicitado.

    Uso:
        require_seller_session(request, deal)

    Debe ejecutarse antes de exponer datos privados o
    realizar acciones reservadas al vendedor.
    """
    cookie_value = request.cookies.get(
        settings.SELLER_COOKIE_NAME
    )

    if not cookie_value:
        raise HTTPException(
            status_code=401,
            detail=SELLER_AUTH_ERROR,
        )

    if not verify_seller_session_cookie(
        cookie_value=cookie_value,
        expected_deal_id=deal.id,
        expected_seller_hash=deal.seller_secret_hash,
    ):
        raise HTTPException(
            status_code=401,
            detail=SELLER_AUTH_ERROR,
        )


# ============================================================
# CONTRATO PUBLICO
# ============================================================

__all__ = [
    "generate_seller_secret",
    "hash_seller_secret",
    "verify_seller_secret",
    "create_seller_session_cookie_value",
    "verify_seller_session_cookie",
    "set_seller_session_cookie",
    "clear_seller_session_cookie",
    "require_seller_session",
]
