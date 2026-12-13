
"""
Lacre - Nucleo criptografico.

Responsabilidades:
- Derivacion de subclaves mediante HKDF-SHA256.
- Cifrado autenticado AES-256-GCM.
- Hashes SHA-256 y comparaciones en tiempo constante.
- Proteccion criptografica de PINs.
- Secretos protegidos para pases fisicos dinamicos.
- Tokens temporales de descarga.

Los secretos nunca deben escribirse en logs ni exponerse
mediante respuestas HTTP.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from itsdangerous import BadData, URLSafeTimedSerializer

from app.config import settings


# ============================================================
# CONSTANTES CRIPTOGRAFICAS
# ============================================================

AES_KEY_BYTES: Final[int] = 32
AES_NONCE_BYTES: Final[int] = 12
AES_TAG_BYTES: Final[int] = 16

TOTP_SECRET_BYTES: Final[int] = 16
TOTP_PROTECTED_BYTES: Final[int] = (
    AES_NONCE_BYTES + TOTP_SECRET_BYTES + AES_TAG_BYTES
)
TOTP_PROTECTED_B64_LENGTH: Final[int] = 60

DEFAULT_QR_STEP_SECONDS: Final[int] = 30
DEFAULT_DOWNLOAD_MAX_AGE: Final[int] = 900

DOWNLOAD_TOKEN_SALT: Final[str] = "lacre-download-v1"

HKDF_SALT: Final[bytes] = b"Lacre/HKDF-SHA256/v1"

DOMAIN_VAULT: Final[bytes] = b"Lacre/v1/aes-gcm/vault"
DOMAIN_TOTP: Final[bytes] = b"Lacre/v1/aes-gcm/totp"
DOMAIN_PIN: Final[bytes] = b"Lacre/v1/hmac/delivery-pin"
DOMAIN_SELLER: Final[bytes] = b"Lacre/v1/hmac/seller-secret"
DOMAIN_FORENSICS: Final[bytes] = b"Lacre/v1/hmac/forensics"

PIN_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[0-9]{6}"
)

SHA256_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[0-9a-f]{64}"
)


# ============================================================
# EXCEPCIONES
# ============================================================

class VaultDecryptionError(Exception):
    """
    Error generico de descifrado autenticado.

    No distingue publicamente entre clave incorrecta,
    nonce invalido, AAD alterado o ciphertext manipulado.
    """


# ============================================================
# HELPERS INTERNOS
# ============================================================

def _get_signing_secret() -> str:
    """
    Obtiene el secreto de firma.

    Compatible con str y pydantic.SecretStr.
    """
    value = settings.SIGNING_SECRET_KEY

    if hasattr(value, "get_secret_value"):
        value = value.get_secret_value()

    if not isinstance(value, str) or not value:
        raise ValueError(
            "Lacre: secreto de firma no configurado."
        )

    return value


def _validate_deal_id(deal_id: str) -> None:
    """
    Valida el identificador conforme a String(32).

    No presupone un formato UUID especifico.
    """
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


def _canonical_json_bytes(value: object) -> bytes:
    """Serializacion JSON deterministica."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def _b64url_decode(value: str) -> bytes:
    """
    Decodificacion Base64 URL-safe estricta y canonica.

    Rechaza caracteres ajenos al alfabeto URL-safe,
    padding incorrecto y representaciones alternativas.
    """
    if not isinstance(value, str) or not value:
        raise ValueError(
            "Lacre: formato criptografico invalido."
        )

    if re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value) is None:
        raise ValueError(
            "Lacre: formato criptografico invalido."
        )

    decoded = base64.b64decode(
        value.encode("ascii"),
        altchars=b"-_",
        validate=True,
    )

    if _b64url_encode(decoded) != value:
        raise ValueError(
            "Lacre: formato criptografico invalido."
        )

    return decoded


def _validate_positive_integer(
    value: int,
    field_name: str,
) -> None:
    if type(value) is not int or value <= 0:
        raise ValueError(
            f"Lacre: {field_name} debe ser un entero positivo."
        )


def _resolve_timestamp(now_ts: int | None) -> int:
    if now_ts is None:
        return int(time.time())

    if type(now_ts) is not int or now_ts < 0:
        raise ValueError(
            "Lacre: referencia temporal invalida."
        )

    return now_ts


# ============================================================
# DERIVACION DE SUBCLAVES
# ============================================================

def _derive_subkey(domain: bytes) -> bytes:
    """
    Deriva una subclave de 256 bits mediante HKDF-SHA256.

    La entrada combina la clave maestra y el secreto
    de firma mediante prefijos de longitud.

    El campo info proporciona separacion de dominios.
    """
    vault_key = settings.get_vault_key_bytes()
    signing_secret = _get_signing_secret().encode("utf-8")

    if len(vault_key) != AES_KEY_BYTES:
        raise ValueError(
            "Lacre: configuracion criptografica invalida."
        )

    key_material = (
        len(vault_key).to_bytes(4, "big")
        + vault_key
        + len(signing_secret).to_bytes(4, "big")
        + signing_secret
    )

    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=AES_KEY_BYTES,
        salt=HKDF_SALT,
        info=domain,
    )

    return hkdf.derive(key_material)


def derive_vault_key() -> bytes:
    """Subclave exclusiva para cifrado de la boveda."""
    return _derive_subkey(DOMAIN_VAULT)


def derive_totp_key() -> bytes:
    """Subclave exclusiva para proteger secretos TOTP."""
    return _derive_subkey(DOMAIN_TOTP)


def derive_pin_key() -> bytes:
    """Subclave exclusiva para HMAC de PINs."""
    return _derive_subkey(DOMAIN_PIN)


def derive_seller_key() -> bytes:
    """Subclave exclusiva para autenticacion del vendedor."""
    return _derive_subkey(DOMAIN_SELLER)


def derive_forensics_key() -> bytes:
    """Subclave exclusiva para integridad forense."""
    return _derive_subkey(DOMAIN_FORENSICS)


# ============================================================
# HASHES Y COMPARACIONES SEGURAS
# ============================================================

def sha256_hex(data: bytes) -> str:
    """Devuelve SHA-256 hexadecimal de 64 caracteres."""
    if not isinstance(data, bytes):
        raise TypeError(
            "Lacre: se requieren datos binarios."
        )

    return hashlib.sha256(data).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    """
    Compara cadenas mediante hmac.compare_digest.

    La conversion a bytes permite comparar texto Unicode
    sin las restricciones ASCII de compare_digest(str).
    """
    if not isinstance(a, str) or not isinstance(b, str):
        return False

    try:
        return hmac.compare_digest(
            a.encode("utf-8"),
            b.encode("utf-8"),
        )
    except UnicodeError:
        return False


# ============================================================
# CIFRADO AUTENTICADO AES-256-GCM
# ============================================================

def encrypt_bytes(
    plaintext: bytes,
    aad: bytes,
) -> tuple[bytes, str]:
    """
    Cifra datos mediante AES-256-GCM.

    Retorna:
        ciphertext con etiqueta GCM de 16 bytes.
        nonce Base64 URL-safe.

    El AAD no se cifra, pero queda autenticado.
    """
    if not isinstance(plaintext, bytes):
        raise TypeError(
            "Lacre: contenido binario invalido."
        )

    if not isinstance(aad, bytes) or not aad:
        raise ValueError(
            "Lacre: datos de autenticacion requeridos."
        )

    nonce = secrets.token_bytes(AES_NONCE_BYTES)
    aesgcm = AESGCM(derive_vault_key())

    ciphertext = aesgcm.encrypt(
        nonce,
        plaintext,
        aad,
    )

    return ciphertext, _b64url_encode(nonce)


def decrypt_bytes(
    ciphertext: bytes,
    nonce_b64: str,
    aad: bytes,
) -> bytes:
    """
    Descifra y autentica contenido AES-256-GCM.

    Nunca retorna contenido parcialmente autenticado.
    """
    try:
        if (
            not isinstance(ciphertext, bytes)
            or len(ciphertext) < AES_TAG_BYTES
        ):
            raise ValueError("Invalid ciphertext")

        if not isinstance(aad, bytes) or not aad:
            raise ValueError("Invalid AAD")

        if not isinstance(nonce_b64, str):
            raise ValueError("Invalid nonce")

        if len(nonce_b64) != 16:
            raise ValueError("Invalid nonce length")

        nonce = _b64url_decode(nonce_b64)

        if len(nonce) != AES_NONCE_BYTES:
            raise ValueError("Invalid nonce")

        aesgcm = AESGCM(derive_vault_key())

        return aesgcm.decrypt(
            nonce,
            ciphertext,
            aad,
        )

    except (
        InvalidTag,
        ValueError,
        TypeError,
        binascii.Error,
        UnicodeError,
        OverflowError,
    ):
        raise VaultDecryptionError(
            "Lacre: no fue posible autenticar "
            "el contenido sellado."
        ) from None


def encrypt_text_b64(
    text: str,
    aad: bytes,
) -> tuple[str, str]:
    """
    Cifra texto UTF-8 y devuelve ciphertext y nonce
    codificados en Base64 URL-safe.
    """
    if not isinstance(text, str):
        raise TypeError(
            "Lacre: contenido textual invalido."
        )

    ciphertext, nonce_b64 = encrypt_bytes(
        text.encode("utf-8"),
        aad,
    )

    return _b64url_encode(ciphertext), nonce_b64


def decrypt_text_b64(
    ciphertext_b64: str,
    nonce_b64: str,
    aad: bytes,
) -> str:
    """Descifra texto autenticado y valida UTF-8."""
    try:
        ciphertext = _b64url_decode(ciphertext_b64)

        plaintext = decrypt_bytes(
            ciphertext,
            nonce_b64,
            aad,
        )

        return plaintext.decode("utf-8")

    except (
        ValueError,
        TypeError,
        binascii.Error,
        UnicodeError,
    ):
        raise VaultDecryptionError(
            "Lacre: no fue posible autenticar "
            "el contenido sellado."
        ) from None


# ============================================================
# PIN DE ENTREGA FISICA
# ============================================================

def generate_delivery_pin() -> str:
    """
    Genera un PIN uniforme de seis digitos.

    Conserva ceros iniciales.
    """
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_delivery_pin(
    deal_id: str,
    pin: str,
) -> str:
    """
    Calcula HMAC-SHA256 vinculado al trato.

    El resultado ocupa exactamente 64 caracteres hex.
    """
    _validate_deal_id(deal_id)

    if (
        not isinstance(pin, str)
        or PIN_PATTERN.fullmatch(pin) is None
    ):
        raise ValueError(
            "Lacre: el PIN debe contener seis digitos."
        )

    message = _canonical_json_bytes(
        {
            "version": 1,
            "purpose": "delivery-pin",
            "deal_id": deal_id,
            "pin": pin,
        }
    )

    return hmac.new(
        derive_pin_key(),
        message,
        hashlib.sha256,
    ).hexdigest()


def verify_delivery_pin(
    deal_id: str,
    pin: str,
    expected_hash: str,
) -> bool:
    """Verifica el PIN sin comparaciones directas."""
    if (
        not isinstance(expected_hash, str)
        or SHA256_PATTERN.fullmatch(expected_hash) is None
    ):
        return False

    try:
        candidate_hash = hash_delivery_pin(
            deal_id,
            pin,
        )
    except (ValueError, TypeError):
        return False

    return constant_time_equals(
        candidate_hash,
        expected_hash,
    )


# ============================================================
# SECRETOS PROTEGIDOS PARA QR DINAMICO
# ============================================================

def generate_protected_totp_secret(
    deal_id: str,
) -> str:
    """
    Genera y cifra un secreto aleatorio de 128 bits.

    Formato binario:
        nonce:      12 bytes
        ciphertext: 16 bytes
        tag GCM:    16 bytes

    Total:
        44 bytes binarios.
        60 caracteres Base64 URL-safe.

    Compatible con Deal.totp_secret_b64 String(64).
    """
    _validate_deal_id(deal_id)

    secret = secrets.token_bytes(TOTP_SECRET_BYTES)
    nonce = secrets.token_bytes(AES_NONCE_BYTES)

    aesgcm = AESGCM(derive_totp_key())

    ciphertext = aesgcm.encrypt(
        nonce,
        secret,
        deal_id.encode("utf-8"),
    )

    protected_secret = _b64url_encode(
        nonce + ciphertext
    )

    if len(protected_secret) != TOTP_PROTECTED_B64_LENGTH:
        raise RuntimeError(
            "Lacre: formato de secreto protegido invalido."
        )

    return protected_secret


def _decrypt_protected_totp_secret(
    deal_id: str,
    protected_secret: str,
) -> bytes:
    """Recupera internamente el secreto del pase fisico."""
    try:
        _validate_deal_id(deal_id)

        if (
            not isinstance(protected_secret, str)
            or len(protected_secret)
            != TOTP_PROTECTED_B64_LENGTH
        ):
            raise ValueError("Invalid protected secret")

        raw = _b64url_decode(protected_secret)

        if len(raw) != TOTP_PROTECTED_BYTES:
            raise ValueError("Invalid protected secret")

        nonce = raw[:AES_NONCE_BYTES]
        ciphertext = raw[AES_NONCE_BYTES:]

        aesgcm = AESGCM(derive_totp_key())

        secret = aesgcm.decrypt(
            nonce,
            ciphertext,
            deal_id.encode("utf-8"),
        )

        if len(secret) != TOTP_SECRET_BYTES:
            raise ValueError("Invalid secret length")

        return secret

    except (
        InvalidTag,
        ValueError,
        TypeError,
        binascii.Error,
        UnicodeError,
    ):
        raise VaultDecryptionError(
            "Lacre: pase fisico no autentico o invalido."
        ) from None


# ============================================================
# QR DINAMICO POR VENTANAS TEMPORALES
# ============================================================

def _build_qr_signature(
    deal_id: str,
    secret: bytes,
    window: int,
    step_seconds: int,
) -> str:
    """
    Firma una ventana temporal vinculada al trato.

    Utiliza HMAC-SHA256 completo, sin truncarlo a seis
    digitos como un TOTP convencional.
    """
    message = _canonical_json_bytes(
        {
            "version": 1,
            "purpose": "physical-handoff",
            "deal_id": deal_id,
            "window": window,
            "step_seconds": step_seconds,
        }
    )

    signature = hmac.new(
        secret,
        message,
        hashlib.sha256,
    ).digest()

    return _b64url_encode(signature)


def build_dynamic_qr_token(
    deal_id: str,
    protected_secret: str,
    now_ts: int | None = None,
    step_seconds: int = DEFAULT_QR_STEP_SECONDS,
) -> tuple[str, int]:
    """
    Genera un token QR autenticado y rotativo.

    Formato:
        lq1.<ventana_temporal>.<firma_base64>

    Retorna:
        token firmado.
        segundos restantes hasta la siguiente ventana.
    """
    _validate_positive_integer(
        step_seconds,
        "step_seconds",
    )

    timestamp = _resolve_timestamp(now_ts)

    secret = _decrypt_protected_totp_secret(
        deal_id,
        protected_secret,
    )

    window = timestamp // step_seconds

    signature = _build_qr_signature(
        deal_id,
        secret,
        window,
        step_seconds,
    )

    token = f"lq1.{window}.{signature}"

    seconds_remaining = (
        step_seconds - timestamp % step_seconds
    )

    return token, seconds_remaining


def verify_dynamic_qr_token(
    deal_id: str,
    protected_secret: str,
    token: str,
    now_ts: int | None = None,
    step_seconds: int = DEFAULT_QR_STEP_SECONDS,
    skew_windows: int = 1,
) -> bool:
    """
    Verifica la firma y vigencia de un token QR.

    Por defecto acepta la ventana actual y una ventana
    adyacente en cada direccion por deriva de reloj.

    La prevencion de reutilizacion debe aplicarse mediante
    el estado persistente del trato.
    """
    try:
        _validate_positive_integer(
            step_seconds,
            "step_seconds",
        )

        if (
            type(skew_windows) is not int
            or not 0 <= skew_windows <= 1
        ):
            return False

        if (
            not isinstance(token, str)
            or not 1 <= len(token) <= 128
        ):
            return False

        parts = token.split(".")

        if len(parts) != 3:
            return False

        version, window_text, received_signature = parts

        if version != "lq1":
            return False

        if re.fullmatch(
            r"(0|[1-9][0-9]{0,19})",
            window_text,
        ) is None:
            return False

        if len(received_signature) != 44:
            return False

        signature_bytes = _b64url_decode(
            received_signature
        )

        if len(signature_bytes) != 32:
            return False

        token_window = int(window_text)
        timestamp = _resolve_timestamp(now_ts)
        current_window = timestamp // step_seconds

        if abs(token_window - current_window) > skew_windows:
            return False

        secret = _decrypt_protected_totp_secret(
            deal_id,
            protected_secret,
        )

        expected_signature = _build_qr_signature(
            deal_id,
            secret,
            token_window,
            step_seconds,
        )

        return constant_time_equals(
            received_signature,
            expected_signature,
        )

    except (
        VaultDecryptionError,
        ValueError,
        TypeError,
        binascii.Error,
        UnicodeError,
        OverflowError,
    ):
        return False


# ============================================================
# TOKENS TEMPORALES DE DESCARGA
# ============================================================

def _download_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(
        secret_key=_get_signing_secret(),
        salt=DOWNLOAD_TOKEN_SALT,
        signer_kwargs={
            "key_derivation": "hmac",
            "digest_method": hashlib.sha256,
        },
    )


def create_download_token(deal_id: str) -> str:
    """
    Emite un token temporal vinculado a un trato.

    El llamador debe verificar el estado PAID antes
    de emitirlo.
    """
    _validate_deal_id(deal_id)

    return _download_serializer().dumps(
        {
            "version": 1,
            "purpose": "download",
            "deal_id": deal_id,
        }
    )


def verify_download_token(
    token: str,
    expected_deal_id: str,
    max_age_seconds: int = DEFAULT_DOWNLOAD_MAX_AGE,
) -> bool:
    """
    Verifica firma, antiguedad, proposito y trato.

    No sustituye las comprobaciones de estado, TTL,
    archivos purgados ni limite de descargas.
    """
    try:
        _validate_deal_id(expected_deal_id)

        _validate_positive_integer(
            max_age_seconds,
            "max_age_seconds",
        )

        if (
            not isinstance(token, str)
            or not 1 <= len(token) <= 2048
        ):
            return False

        payload = _download_serializer().loads(
            token,
            max_age=max_age_seconds,
        )

        if not isinstance(payload, dict):
            return False

        if payload.get("version") != 1:
            return False

        if payload.get("purpose") != "download":
            return False

        return constant_time_equals(
            payload.get("deal_id", ""),
            expected_deal_id,
        )

    except (
        BadData,
        ValueError,
        TypeError,
        UnicodeError,
        OverflowError,
    ):
        return False


# ============================================================
# CONTRATO PUBLICO
# ============================================================

__all__ = [
    "VaultDecryptionError",
    "derive_vault_key",
    "derive_totp_key",
    "derive_pin_key",
    "derive_seller_key",
    "derive_forensics_key",
    "sha256_hex",
    "constant_time_equals",
    "encrypt_bytes",
    "decrypt_bytes",
    "encrypt_text_b64",
    "decrypt_text_b64",
    "generate_delivery_pin",
    "hash_delivery_pin",
    "verify_delivery_pin",
    "generate_protected_totp_secret",
    "build_dynamic_qr_token",
    "verify_dynamic_qr_token",
    "create_download_token",
    "verify_download_token",
]
