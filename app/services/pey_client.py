
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import settings
from app.models import Deal


class PeyClientError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class PeyChargeResult:
    charge_id: str
    qr_payload: str
    payment_url: str | None
    simulated: bool = False


@dataclass(frozen=True, slots=True)
class ParsedPeyWebhook:
    event_type: str
    external_payment_id: str
    charge_id: str
    amount_cents: int | None
    currency: str | None
    is_paid: bool


MAX_WEBHOOK_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 256 * 1024
MAX_QR_LENGTH = 8192


def _secret_value(value: Any) -> str:
    if hasattr(value, "get_secret_value"):
        return value.get_secret_value()
    return str(value or "")


def _reject_duplicate_keys(
    pairs: list[tuple[str, Any]],
) -> dict[str, Any]:
    result: dict[str, Any] = {}

    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value

    return result


def _reject_json_constant(value: str) -> Any:
    raise ValueError("Invalid JSON constant")


def _decode_json(
    raw_body: bytes,
    max_bytes: int,
) -> dict[str, Any]:
    if not raw_body or len(raw_body) > max_bytes:
        raise PeyClientError(
            "Lacre: tamano de mensaje de pago invalido."
        )

    try:
        payload = json.loads(
            raw_body.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_json_constant,
        )

        if not isinstance(payload, dict):
            raise ValueError

        return payload

    except (ValueError, UnicodeError, RecursionError):
        raise PeyClientError(
            "Lacre: mensaje de pago invalido."
        ) from None


def _required_string(
    payload: dict[str, Any],
    key: str,
    max_length: int,
) -> str:
    value = payload.get(key)

    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value) > max_length
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
    ):
        raise PeyClientError(
            "Lacre: respuesta de pago incompleta o invalida."
        )

    return value


def _optional_payment_url(value: Any) -> str | None:
    if value is None:
        return None

    if (
        not isinstance(value, str)
        or not value
        or len(value) > 4096
        or any(ord(char) <= 32 or ord(char) == 127 for char in value)
    ):
        raise PeyClientError(
            "Lacre: URL de pago invalida."
        )

    try:
        parsed = urlsplit(value)

        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError

    except ValueError:
        raise PeyClientError(
            "Lacre: URL de pago invalida."
        ) from None

    return value


def _build_charge_url() -> str:
    base = str(settings.PEY_API_BASE_URL).rstrip("/")
    path = settings.PEY_CREATE_CHARGE_PATH

    try:
        parsed = urlsplit(base)

        if (
            parsed.scheme != "https"
            or parsed.hostname != "api.pey.mx"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 443)
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise ValueError

        if not re.fullmatch(r"/[A-Za-z0-9_/-]+", path):
            raise ValueError

        return base + path

    except ValueError:
        raise PeyClientError(
            "Lacre: configuracion del proveedor de pagos invalida."
        ) from None


def create_codi_charge(deal: Deal) -> PeyChargeResult:
    if (
        type(deal.amount_cents) is not int
        or not 1 <= deal.amount_cents <= 2_147_483_647
        or deal.currency != "MXN"
    ):
        raise PeyClientError(
            "Lacre: importe o moneda del trato invalido."
        )

    if settings.ALLOW_LOCAL_SIMULATOR:
        if settings.is_production:
            raise PeyClientError(
                "Lacre: simulador prohibido en produccion."
            )

        return PeyChargeResult(
            charge_id=f"sim_{deal.id[:12]}",
            qr_payload=(
                f"LACRE-SIM-CODI|{deal.id}|{deal.amount_cents}"
            ),
            payment_url=None,
            simulated=True,
        )

    api_key = _secret_value(settings.PEY_API_KEY)

    if not api_key:
        raise PeyClientError(
            "Lacre: proveedor de pagos no configurado."
        )

    url = _build_charge_url()

    # TODO: VERIFICAR CONTRA docs.pey.mx
    # Contrato provisional: nombres de campos, unidades monetarias
    # y referencia comercial. No asumir compatibilidad productiva.
    payload = {
        "amount_cents": deal.amount_cents,
        "currency": deal.currency,
        "reference": deal.id,
        "description": f"Lacre - {deal.id}",
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    try:
        with httpx.Client(
            timeout=httpx.Timeout(10.0),
            follow_redirects=False,
            verify=True,
            trust_env=False,
        ) as client:
            with client.stream(
                "POST", url, json=payload, headers=headers
            ) as response:
                response.raise_for_status()

                body = bytearray()

                for chunk in response.iter_bytes():
                    body.extend(chunk)

                    if len(body) > MAX_RESPONSE_BYTES:
                        raise PeyClientError(
                            "Lacre: respuesta de pago demasiado grande."
                        )

        result = _decode_json(bytes(body), MAX_RESPONSE_BYTES)

    except httpx.TimeoutException:
        raise PeyClientError(
            "Lacre: tiempo de espera agotado al solicitar el cobro."
        ) from None

    except httpx.HTTPError:
        raise PeyClientError(
            "Lacre: no fue posible solicitar el cobro."
        ) from None

    # TODO: VERIFICAR CONTRA docs.pey.mx
    # Confirmar estructura JSON, identificador y contenido del QR.
    charge_id = _required_string(result, "id", 128)
    qr_payload = _required_string(result, "qr_payload", MAX_QR_LENGTH)
    payment_url = _optional_payment_url(result.get("payment_url"))

    return PeyChargeResult(
        charge_id=charge_id,
        qr_payload=qr_payload,
        payment_url=payment_url,
        simulated=False,
    )


def parse_pey_webhook_payload(
    raw_body: bytes,
) -> ParsedPeyWebhook:
    payload = _decode_json(raw_body, MAX_WEBHOOK_BYTES)

    # TODO: VERIFICAR CONTRA docs.pey.mx
    # Estructura provisional compartida con el simulador local.
    # La firma debe verificarse ANTES de invocar este parser.
    event_type = _required_string(payload, "type", 64)

    data = payload.get("data")

    if not isinstance(data, dict):
        raise PeyClientError(
            "Lacre: datos de notificacion de pago invalidos."
        )

    # TODO: VERIFICAR CONTRA docs.pey.mx
    external_payment_id = _required_string(data, "payment_id", 128)
    charge_id = _required_string(data, "charge_id", 128)

    amount_cents = data.get("amount_cents")
    currency = data.get("currency")
    status = data.get("status")

    if amount_cents is not None and (
        type(amount_cents) is not int
        or not 1 <= amount_cents <= 2_147_483_647
    ):
        raise PeyClientError(
            "Lacre: importe de notificacion invalido."
        )

    if currency is not None and (
        not isinstance(currency, str)
        or not re.fullmatch(r"[A-Z]{3}", currency)
    ):
        raise PeyClientError(
            "Lacre: moneda de notificacion invalida."
        )

    if status is not None and not isinstance(status, str):
        raise PeyClientError(
            "Lacre: estado de pago invalido."
        )

    # TODO: VERIFICAR CONTRA docs.pey.mx
    # Exigir coincidencia exacta de evento y estado.
    is_paid = (
        event_type == "payment.confirmed"
        and status == "paid"
    )

    if is_paid and (amount_cents is None or currency is None):
        raise PeyClientError(
            "Lacre: confirmacion de pago sin importe o moneda."
        )

    return ParsedPeyWebhook(
        event_type=event_type,
        external_payment_id=external_payment_id,
        charge_id=charge_id,
        amount_cents=amount_cents,
        currency=currency,
        is_paid=is_paid,
    )
