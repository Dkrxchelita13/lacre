from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import get_db
from app.models import Deal, DealStatus, WebhookEvent, utc_now
from app.security.forensics import append_audit_event
from app.security.webhooks import (
    WebhookVerificationError,
    verify_standard_webhook,
)
from app.services.pey_client import (
    PeyClientError,
    parse_pey_webhook_payload,
)
from app.services.sse import deal_event_bus


router = APIRouter(
    prefix="/api/webhooks",
    tags=["webhooks"],
)

MAX_WEBHOOK_BYTES = 256 * 1024


def get_webhook_secret() -> str:
    if settings.PEY_WEBHOOK_SECRET.strip():
        return settings.PEY_WEBHOOK_SECRET

    if settings.ALLOW_LOCAL_SIMULATOR and not settings.is_production:
        return hmac.new(
            settings.SIGNING_SECRET_KEY.encode("utf-8"),
            b"lacre-local-webhook-v1",
            hashlib.sha256,
        ).hexdigest()

    raise HTTPException(
        status_code=503,
        detail="Lacre: servicio de pagos no configurado.",
    )


def process_verified_payment_webhook(
    db: Session,
    raw_body: bytes,
    headers: Mapping[str, str],
) -> dict[str, Any]:

    if len(raw_body) > MAX_WEBHOOK_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Lacre: webhook demasiado grande.",
        )

    try:
        metadata = verify_standard_webhook(
            raw_body,
            headers,
            get_webhook_secret(),
        )
    except WebhookVerificationError:
        raise HTTPException(
            status_code=401,
            detail="Lacre: firma de webhook invalida.",
        ) from None

    try:
        parsed = parse_pey_webhook_payload(raw_body)
    except PeyClientError:
        raise HTTPException(
            status_code=400,
            detail="Lacre: contenido de webhook invalido.",
        ) from None

    if (
        not metadata.webhook_id
        or len(metadata.webhook_id) > 128
        or not parsed.event_type
        or len(parsed.event_type) > 64
        or not parsed.charge_id
        or len(parsed.charge_id) > 128
        or not parsed.external_payment_id
        or len(parsed.external_payment_id) > 128
    ):
        raise HTTPException(
            status_code=400,
            detail="Lacre: identificadores de pago invalidos.",
        )

    existing = db.scalar(
        select(WebhookEvent).where(
            WebhookEvent.webhook_id == metadata.webhook_id
        )
    )

    if existing is not None:
        return {
            "status": (
                "already_processed"
                if existing.processed
                else "already_received"
            )
        }

    processed_payment = db.scalar(
        select(WebhookEvent).where(
            WebhookEvent.external_payment_id
            == parsed.external_payment_id,
        )
    )

    if processed_payment is not None:
        return {"status": "already_processed" if processed_payment.processed else "already_received"}

    matches = db.scalars(
        select(Deal)
        .where(Deal.pey_charge_id == parsed.charge_id)
        .with_for_update()
        .limit(2)
    ).all()

    if len(matches) > 1:
        raise HTTPException(
            status_code=409,
            detail="Lacre: identificador de cobro ambiguo.",
        )

    deal = matches[0] if matches else None

    webhook_event = WebhookEvent(
        webhook_id=metadata.webhook_id,
        external_payment_id=None,
        deal_id=deal.id if deal else None,
        event_type=parsed.event_type,
        payload_sha256=metadata.payload_sha256,
        signature_valid=True,
        processed=False,
    )

    db.add(webhook_event)

    try:
        db.flush()
    except IntegrityError:
        db.rollback()

        duplicate = db.scalar(
            select(WebhookEvent).where(
                WebhookEvent.webhook_id == metadata.webhook_id
            )
        )

        if duplicate is not None:
            return {"status": "already_received"}

        raise

    if deal is None:
        db.commit()
        return {"status": "unknown_charge"}

    if not parsed.is_paid:
        db.commit()
        return {"status": "payment_not_confirmed"}

    now = utc_now()

    if (
        parsed.amount_cents != deal.amount_cents
        or parsed.currency != deal.currency
    ):
        append_audit_event(
            db,
            deal_id=deal.id,
            event_type="PAYMENT_MISMATCH",
            actor_role="PAYMENT_PROVIDER",
            summary="Importe o moneda de pago no coincidente.",
            payload_sha256=metadata.payload_sha256,
        )

        db.commit()

        raise HTTPException(
            status_code=422,
            detail="Lacre: importe o moneda incorrectos.",
        )

    if deal.status in (DealStatus.PAID, DealStatus.DELIVERED):
        return _record_duplicate_payment(db, deal, webhook_event, parsed, metadata)

    if deal.expires_at <= now:
        append_audit_event(
            db,
            deal_id=deal.id,
            event_type="PAYMENT_AFTER_EXPIRATION",
            actor_role="PAYMENT_PROVIDER",
            summary="Confirmacion recibida fuera de vigencia.",
            payload_sha256=metadata.payload_sha256,
        )

        db.commit()

        raise HTTPException(
            status_code=409,
            detail="Lacre: el trato ha expirado.",
        )

    result = db.execute(
        update(Deal)
        .where(
            Deal.id == deal.id,
            Deal.status == DealStatus.PENDING_PAYMENT,
            Deal.expires_at > now,
        )
        .values(
            status=DealStatus.PAID,
            paid_at=now,
        )
    )

    if result.rowcount != 1:
        db.refresh(deal)
        if deal.status in (DealStatus.PAID, DealStatus.DELIVERED):
            return _record_duplicate_payment(db, deal, webhook_event, parsed, metadata)
        db.commit()
        return {"status": "transition_not_required"}

    webhook_event.external_payment_id = (
        parsed.external_payment_id
    )
    webhook_event.processed = True

    try:
        db.flush()

        append_audit_event(
            db,
            deal_id=deal.id,
            event_type="PAYMENT_CONFIRMED",
            actor_role="PAYMENT_PROVIDER",
            summary="Pago confirmado y validado por Lacre.",
            payload_sha256=metadata.payload_sha256,
        )

        db.commit()

    except IntegrityError:
        db.rollback()

        duplicate = db.scalar(
            select(WebhookEvent).where(
                WebhookEvent.external_payment_id
                == parsed.external_payment_id,
                WebhookEvent.processed.is_(True),
            )
        )

        if duplicate is not None:
            return {"status": "already_processed"}

        raise

    deal_event_bus.publish(
        deal.id,
        "deal_updated",
        {"status": DealStatus.PAID.value},
    )

    return {
        "status": "processed",
        "deal_id": deal.id,
    }


def _record_duplicate_payment(db, deal, webhook_event, parsed, metadata):
    webhook_event.external_payment_id = parsed.external_payment_id
    try:
        db.flush()
        append_audit_event(
            db, deal_id=deal.id, event_type="DUPLICATE_PAYMENT_IGNORED",
            actor_role="PAYMENT_PROVIDER",
            summary="Pago adicional recibido; entrega no repetida. Requiere conciliacion.",
            payload_sha256=metadata.payload_sha256,
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(WebhookEvent).where(
            WebhookEvent.external_payment_id == parsed.external_payment_id))
        if existing is not None:
            return {"status": "already_processed" if existing.processed else "already_received"}
        raise
    return {"status": "duplicate_payment_ignored"}


@router.post("/pey")
async def pey_webhook(
    request: Request,
    db: Session = Depends(get_db),
):
    body = bytearray()

    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_WEBHOOK_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Lacre: webhook demasiado grande.",
            )

        body.extend(chunk)

    return await run_in_threadpool(
        process_verified_payment_webhook,
        db,
        bytes(body),
        request.headers,
    )
