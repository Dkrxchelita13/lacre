from __future__ import annotations

import hashlib
import io
import json
import re
import time
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session


# ============================================================
# Helpers de integracion
# ============================================================

def create_deal(
    client,
    csrf_headers,
    sample_png_bytes=None,
    physical=False,
):
    data = {
        "title": "Entrega de prueba Lacre",
        "description": "Prueba automatizada de seguridad",
        "mode": (
            "PHYSICAL_HANDOFF"
            if physical
            else "DIGITAL_FILE"
        ),
        "amount_cents": "1",
        "ttl_hours": "24",
    }

    kwargs = {}

    if physical:
        data["handoff_note"] = (
            "Entregar producto al comprador autorizado."
        )
    else:
        kwargs["files"] = {
            "file": (
                "confidencial.png",
                sample_png_bytes,
                "image/png",
            )
        }

    response = client.post(
        "/api/deals",
        data=data,
        headers=csrf_headers,
        **kwargs,
    )

    assert response.status_code == 201, response.text

    result = response.json()

    assert result["status"] == "CREATED"
    assert result["deal_id"]
    assert result["seller_secret"]

    return result


def get_deal(client, deal_id):
    response = client.get(f"/api/deals/{deal_id}")

    assert response.status_code == 200, response.text

    return response.json()


def create_charge(client, csrf_headers, deal_id):
    response = client.post(
        f"/api/deals/{deal_id}/charge",
        headers=csrf_headers,
    )

    assert response.status_code == 200, response.text

    from app.database import engine
    from app.models import Deal

    with Session(engine) as db:
        deal = db.get(Deal, deal_id)

        assert deal is not None
        assert deal.pey_charge_id
        assert deal.pey_charge_id.startswith("sim_")

        return deal.pey_charge_id


def simulate_payment(client, csrf_headers, deal_id):
    create_charge(client, csrf_headers, deal_id)

    response = client.post(
        f"/api/deals/{deal_id}/simulate-paid",
        headers=csrf_headers,
    )

    assert response.status_code == 200, response.text

    deal = get_deal(client, deal_id)

    assert deal["status"] == "PAID"

    return deal


def signed_payment(
    charge_id,
    amount_cents=1,
    currency="MXN",
    timestamp=None,
    invalid_signature=False,
):
    from app.routes.webhooks import get_webhook_secret
    from app.security.webhooks import sign_standard_webhook

    from app.services.pey_client import encode_payment_amount
    payload = {
        "type": "codi.qr.payment_received",
        "transactionId": f"pay_{uuid4().hex}",
        "codiQrId": charge_id,
        "apiKeyId": "test_key",
        "concept": "Lacre test",
        "datePaid": int(time.time()),
        "numRef": "0",
        "metadata": {},
    }
    if currency != "MXN":
        payload["currency"] = currency
    raw_body = encode_payment_amount(payload, amount_cents)

    secret = (
        "invalid-test-signing-secret"
        if invalid_signature
        else get_webhook_secret()
    )

    headers = sign_standard_webhook(
        raw_body,
        secret,
        webhook_id=f"evt_{uuid4().hex}",
        timestamp=timestamp,
    )

    headers["Content-Type"] = "application/json"

    return raw_body, headers


def count_audit_events(deal_id, event_type):
    from app.database import engine
    from app.models import AuditLog

    with Session(engine) as db:
        return db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.deal_id == deal_id,
                AuditLog.event_type == event_type,
            )
        )


def get_delivery_pin(public_view, deal_id):
    # La vista publica puede presentar el PIN junto a la nota.
    # Obtener el PIN sin asumir un formato visual concreto.
    from app.security.crypto import verify_delivery_pin
    from app.database import engine
    from app.models import Deal

    with Session(engine) as db:
        deal = db.get(Deal, deal_id)

        assert deal is not None
        expected_hash = deal.delivery_pin_hash

    serialized = json.dumps(
        public_view,
        ensure_ascii=False,
    )

    candidates = re.findall(
        r"(?<![0-9])[0-9]{6}(?![0-9])",
        serialized,
    )

    for candidate in candidates:
        if verify_delivery_pin(
            deal_id,
            candidate,
            expected_hash,
        ):
            return candidate

    pytest.fail(
        "Lacre: el PIN correcto no fue liberado "
        "en la vista publica despues del pago."
    )


# ============================================================
# 1. Descarga condicionada y tokens
# ============================================================

def test_download_before_payment_is_forbidden(
    client,
    csrf_headers,
    sample_png_bytes,
):
    from app.security.crypto import create_download_token

    created = create_deal(
        client,
        csrf_headers,
        sample_png_bytes,
    )

    deal_id = created["deal_id"]

    token = create_download_token(deal_id)

    response = client.get(
        f"/api/deals/{deal_id}/download",
        params={"token": token},
    )

    assert response.status_code == 403

    public = get_deal(client, deal_id)

    assert public.get("download_token") is None
    assert public["download_count"] == 0


@pytest.mark.parametrize(
    "token_kind",
    ["invalid", "tampered"],
)
def test_invalid_download_token_is_forbidden(
    client,
    csrf_headers,
    sample_png_bytes,
    token_kind,
):
    created = create_deal(
        client,
        csrf_headers,
        sample_png_bytes,
    )

    deal_id = created["deal_id"]

    paid = simulate_payment(
        client,
        csrf_headers,
        deal_id,
    )

    valid_token = paid["download_token"]

    assert valid_token

    if token_kind == "invalid":
        token = "invalid-token"
    else:
        prefix, signature = valid_token.rsplit(".", 1)

        replacement = (
            "A" if signature[0] != "A" else "B"
        )

        token = (
            f"{prefix}."
            f"{replacement}{signature[1:]}"
        )

    response = client.get(
        f"/api/deals/{deal_id}/download",
        params={"token": token},
    )

    assert response.status_code == 403

    assert get_deal(
        client,
        deal_id,
    )["download_count"] == 0

    # Control positivo: el token legitimo debe funcionar.
    valid_response = client.get(
        f"/api/deals/{deal_id}/download",
        params={"token": valid_token},
    )

    assert valid_response.status_code == 200
    assert valid_response.content == sample_png_bytes


# ============================================================
# 2. Cifrado en reposo y vista previa
# ============================================================

def test_vault_encryption_at_rest(
    client,
    csrf_headers,
    sample_png_bytes,
):
    from app.config import settings
    from app.database import engine
    from app.models import Deal
    from app.services.files import unseal_vault_file

    created = create_deal(
        client,
        csrf_headers,
        sample_png_bytes,
    )

    deal_id = created["deal_id"]

    with Session(engine) as db:
        deal = db.get(Deal, deal_id)

        assert deal is not None

        vault_path = (
            settings.STORAGE_VAULT_DIR
            / f"{deal.file_uuid}.enc"
        )

        preview_path = (
            settings.STORAGE_PREVIEWS_DIR
            / deal.preview_filename
        )

        assert vault_path.is_file()
        assert preview_path.is_file()

        encrypted = vault_path.read_bytes()

        assert encrypted != sample_png_bytes
        assert sample_png_bytes not in encrypted

        assert (
            b"LACRE_TEST_CONFIDENTIAL_ORIGINAL"
            not in encrypted
        )

        assert not encrypted.startswith(
            b"\x89PNG\r\n\x1a\n"
        )

        assert unseal_vault_file(deal) == sample_png_bytes

        assert deal.original_file_sha256 == (
            hashlib.sha256(sample_png_bytes).hexdigest()
        )

    response = client.get(
        f"/api/deals/{deal_id}/preview"
    )

    assert response.status_code == 200
    assert response.content != sample_png_bytes

    with Image.open(
        io.BytesIO(response.content)
    ) as preview:
        assert preview.format == "PNG"
        assert preview.width <= 1400

        assert (
            "LACRE_TEST_CONFIDENTIAL_ORIGINAL"
            not in str(preview.info)
        )

        with Image.open(
            io.BytesIO(sample_png_bytes)
        ) as original:
            resized = original.convert("RGB").resize(
                preview.size
            )

            assert (
                preview.convert("RGB").tobytes()
                != resized.tobytes()
            )


# ============================================================
# 3. Validacion de archivos
# ============================================================

def test_disguised_html_upload_is_rejected(
    client,
    csrf_headers,
):
    from app.config import settings

    response = client.post(
        "/api/deals",
        data={
            "title": "Archivo malicioso",
            "description": "Prueba de magic bytes",
            "mode": "DIGITAL_FILE",
            "amount_cents": "1",
            "ttl_hours": "24",
        },
        files={
            "file": (
                "malicioso.png",
                b"<html><script>alert(1)</script></html>",
                "image/png",
            )
        },
        headers=csrf_headers,
    )

    assert response.status_code == 400, response.text

    assert not list(
        settings.STORAGE_VAULT_DIR.iterdir()
    )

    assert not list(
        settings.STORAGE_PREVIEWS_DIR.iterdir()
    )


# ============================================================
# 4. Aislamiento del vendedor y CSRF
# ============================================================

def test_seller_authentication_and_secret_isolation(
    client,
    csrf_headers,
    sample_png_bytes,
):
    created = create_deal(
        client,
        csrf_headers,
        sample_png_bytes,
    )

    deal_id = created["deal_id"]
    secret = created["seller_secret"]

    for field in ("buyer_url", "seller_url"):
        assert secret not in created[field]
        assert "seller_secret" not in created[field]

    private = client.get(
        f"/api/deals/{deal_id}/seller"
    )

    assert private.status_code == 200
    assert secret not in private.text

    public = client.get(
        f"/api/deals/{deal_id}"
    )

    assert public.status_code == 200
    assert secret not in public.text
    assert "seller_secret" not in public.json()

    client.cookies.clear()

    unauthorized = client.get(
        f"/api/deals/{deal_id}/seller"
    )

    assert unauthorized.status_code == 401

    authenticated = client.post(
        f"/api/deals/{deal_id}/seller-auth",
        json={"seller_secret": secret},
        headers=csrf_headers,
    )

    assert authenticated.status_code == 200

    assert "httponly" in (
        authenticated.headers.get(
            "set-cookie",
            "",
        ).lower()
    )

    assert client.get(
        f"/api/deals/{deal_id}/seller"
    ).status_code == 200


def test_mutation_without_csrf_is_rejected(
    client,
    csrf_headers,
    sample_png_bytes,
):
    created = create_deal(
        client,
        csrf_headers,
        sample_png_bytes,
    )

    deal_id = created["deal_id"]

    response = client.post(
        f"/api/deals/{deal_id}/logout"
    )

    assert response.status_code == 403

    cross_origin = client.post(
        f"/api/deals/{deal_id}/logout",
        headers={
            "X-Lacre-CSRF": "1",
            "Origin": "https://attacker.example",
        },
    )

    assert cross_origin.status_code == 403

    assert client.get(
        f"/api/deals/{deal_id}/seller"
    ).status_code == 200


# ============================================================
# 5. Hardening de webhooks
# ============================================================

@pytest.mark.parametrize(
    "attack,expected_status",
    [
        ("invalid_signature", 401),
        ("expired_timestamp", 401),
        ("wrong_amount", 422),
        ("wrong_currency", 422),
    ],
)
def test_webhook_security(
    client,
    csrf_headers,
    sample_png_bytes,
    attack,
    expected_status,
):
    created = create_deal(
        client,
        csrf_headers,
        sample_png_bytes,
    )

    deal_id = created["deal_id"]

    charge_id = create_charge(
        client,
        csrf_headers,
        deal_id,
    )

    raw_body, headers = signed_payment(
        charge_id,
        amount_cents=(
            2 if attack == "wrong_amount" else 1
        ),
        currency=(
            "USD" if attack == "wrong_currency" else "MXN"
        ),
        timestamp=(
            int(time.time()) - 600
            if attack == "expired_timestamp"
            else None
        ),
        invalid_signature=(
            attack == "invalid_signature"
        ),
    )

    response = client.post(
        "/api/webhooks/pey",
        content=raw_body,
        headers=headers,
    )

    assert (
        response.status_code == expected_status
    ), response.text

    public = get_deal(client, deal_id)

    assert public["status"] == "PENDING_PAYMENT"
    assert public.get("download_token") is None

    assert count_audit_events(
        deal_id,
        "PAYMENT_CONFIRMED",
    ) == 0


# ============================================================
# 6. Idempotencia de pagos
# ============================================================

def test_webhook_idempotency(
    client,
    csrf_headers,
    sample_png_bytes,
):
    created = create_deal(
        client,
        csrf_headers,
        sample_png_bytes,
    )

    deal_id = created["deal_id"]

    charge_id = create_charge(
        client,
        csrf_headers,
        deal_id,
    )

    raw_body, headers = signed_payment(charge_id)

    first = client.post(
        "/api/webhooks/pey",
        content=raw_body,
        headers=headers,
    )

    assert first.status_code == 200, first.text

    paid = get_deal(client, deal_id)

    assert paid["status"] == "PAID"

    second = client.post(
        "/api/webhooks/pey",
        content=raw_body,
        headers=headers,
    )

    assert second.status_code == 200, second.text

    assert (
        second.json()["status"]
        == "already_processed"
    )

    assert count_audit_events(
        deal_id,
        "PAYMENT_CONFIRMED",
    ) == 1

    assert get_deal(
        client,
        deal_id,
    )["paid_at"] == paid["paid_at"]


# ============================================================
# 7. Entrega fisica y bloqueo de PIN
# ============================================================

def test_pin_lock_after_five_failed_attempts(
    client,
    csrf_headers,
):
    created = create_deal(
        client,
        csrf_headers,
        physical=True,
    )

    deal_id = created["deal_id"]

    paid = simulate_payment(
        client,
        csrf_headers,
        deal_id,
    )

    correct_pin = get_delivery_pin(paid, deal_id)

    wrong_pin = (
        "000000"
        if correct_pin != "000000"
        else "111111"
    )

    endpoint = (
        f"/api/deals/{deal_id}/verify-handoff"
    )

    for attempt in range(1, 6):
        response = client.post(
            endpoint,
            json={"pin": wrong_pin},
            headers=csrf_headers,
        )

        expected = 423 if attempt == 5 else 403

        assert response.status_code == expected, (
            response.text
        )

    seller = client.get(
        f"/api/deals/{deal_id}/seller"
    )

    assert seller.status_code == 200
    assert seller.json()["pin_attempts"] == 5
    assert seller.json()["pin_locked"] is True

    blocked = client.post(
        endpoint,
        json={"pin": correct_pin},
        headers=csrf_headers,
    )

    assert blocked.status_code == 423

    assert get_deal(
        client,
        deal_id,
    )["status"] == "PAID"

    assert count_audit_events(
        deal_id,
        "HANDOFF_DELIVERED",
    ) == 0


def test_handoff_can_only_be_redeemed_once(
    client,
    csrf_headers,
):
    created = create_deal(
        client,
        csrf_headers,
        physical=True,
    )

    deal_id = created["deal_id"]

    paid = simulate_payment(
        client,
        csrf_headers,
        deal_id,
    )

    correct_pin = get_delivery_pin(paid, deal_id)

    endpoint = (
        f"/api/deals/{deal_id}/verify-handoff"
    )

    first = client.post(
        endpoint,
        json={"pin": correct_pin},
        headers=csrf_headers,
    )

    assert first.status_code == 200, first.text
    assert first.json()["verified"] is True
    assert first.json()["status"] == "DELIVERED"

    second = client.post(
        endpoint,
        json={"pin": correct_pin},
        headers=csrf_headers,
    )

    assert second.status_code == 409

    assert count_audit_events(
        deal_id,
        "HANDOFF_DELIVERED",
    ) == 1


# ============================================================
# 8. Integridad forense
# ============================================================

def test_forensic_chain_detects_database_tampering(
    client,
    csrf_headers,
    sample_png_bytes,
):
    from app.database import engine
    from app.models import AuditLog

    created = create_deal(
        client,
        csrf_headers,
        sample_png_bytes,
    )

    deal_id = created["deal_id"]

    simulate_payment(
        client,
        csrf_headers,
        deal_id,
    )

    endpoint = (
        f"/api/deals/{deal_id}/forensics"
    )

    original = client.get(endpoint)

    assert original.status_code == 200
    assert original.json()["chain_valid"] is True
    assert original.json()["broken_at_seq"] is None

    with Session(engine) as db:
        event = db.scalar(
            select(AuditLog)
            .where(
                AuditLog.deal_id == deal_id,
                AuditLog.event_type == "PAYMENT_CONFIRMED",
            )
        )

        assert event is not None

        broken_seq = event.seq

        result = db.execute(
            update(AuditLog)
            .where(
                AuditLog.deal_id == deal_id,
                AuditLog.seq == broken_seq,
            )
            .values(
                summary="EVIDENCIA ALTERADA MANUALMENTE"
            )
        )

        assert result.rowcount == 1

        db.commit()

    altered = client.get(endpoint)

    assert altered.status_code == 200
    assert altered.json()["chain_valid"] is False

    assert (
        altered.json()["broken_at_seq"]
        == broken_seq
    )


@pytest.mark.parametrize("delivered", [False, True])
def test_pey_additional_payment(client, csrf_headers, delivered):
    from app.database import engine
    from app.models import WebhookEvent
    deal_id = create_deal(client, csrf_headers, physical=True)["deal_id"]
    charge_id = create_charge(client, csrf_headers, deal_id)
    body, headers = signed_payment(charge_id)
    assert client.post("/api/webhooks/pey", content=body, headers=headers).status_code == 200
    if delivered:
        pin = get_delivery_pin(get_deal(client, deal_id), deal_id)
        assert client.post(f"/api/deals/{deal_id}/verify-handoff", json={"pin": pin}, headers=csrf_headers).status_code == 200
    before = get_deal(client, deal_id)
    body, headers = signed_payment(charge_id)
    response = client.post("/api/webhooks/pey", content=body, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "duplicate_payment_ignored"
    assert client.post("/api/webhooks/pey", content=body, headers=headers).status_code == 200
    assert count_audit_events(deal_id, "PAYMENT_CONFIRMED") == 1
    assert count_audit_events(deal_id, "DUPLICATE_PAYMENT_IGNORED") == 1
    assert get_deal(client, deal_id)["status"] == before["status"]
    with Session(engine) as db:
        event = db.scalar(select(WebhookEvent).where(WebhookEvent.external_payment_id == json.loads(body)["transactionId"]))
        assert event is not None and not event.processed


def test_pey_exact_amounts(isolated_app):
    from decimal import Decimal
    from app.services.pey_client import amount_to_cents, encode_payment_amount, PeyClientError
    assert encode_payment_amount({}, 1) == b'{"amount":0.01}'
    assert amount_to_cents(Decimal("0.01")) == 1
    assert amount_to_cents(Decimal("21474836.47")) == 2147483647
    for value in (Decimal("0.011"), Decimal("0.010000000000000000000000000001"), True, "0.01", Decimal("NaN")):
        with pytest.raises(PeyClientError):
            amount_to_cents(value)


def test_pey_create_qr_contract(isolated_app, monkeypatch):
    import httpx
    from datetime import timedelta
    from types import SimpleNamespace
    from decimal import Decimal
    from app.models import utc_now
    from app.services import pey_client
    monkeypatch.setattr(pey_client.settings, "ALLOW_LOCAL_SIMULATOR", False)
    monkeypatch.setattr(pey_client.settings, "PEY_API_KEY", "test-only")
    monkeypatch.setattr(pey_client.settings, "PEY_CREATE_CHARGE_PATH", "/codi/qr")
    def handler(request):
        assert str(request.url) == "https://api.pey.mx/codi/qr"
        assert request.headers["Authorization"] == "Bearer test-only"
        data = json.loads(request.content, parse_float=Decimal)
        assert data["amount"] == Decimal("0.01")
        assert data["generateImage"] is False
        assert 360 <= data["expiration"] <= 3600
        return httpx.Response(201, json={"id": "AB12CD34EF", "qrString": "test-codi-payload"})
    original = httpx.Client
    monkeypatch.setattr(pey_client.httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    deal = SimpleNamespace(id="a" * 32, amount_cents=1, currency="MXN", expires_at=utc_now()+timedelta(hours=1))
    result = pey_client.create_codi_charge(deal)
    assert result.charge_id == "AB12CD34EF"
    assert result.qr_payload == "test-codi-payload"
    assert result.payment_url is None and not result.simulated
