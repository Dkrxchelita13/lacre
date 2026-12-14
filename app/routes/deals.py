from __future__ import annotations

import json
import re
import secrets
from datetime import timedelta
from pathlib import Path
from threading import RLock
from urllib.parse import quote, urlsplit

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    StreamingResponse,
)
from sqlalchemy import case, select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import (
    Deal,
    DealMode,
    DealStatus,
    generate_deal_id,
    utc_now,
)
from app.schemas import (
    DealCreateResponse,
    DealPublicView,
    DealSellerView,
    SellerAuthRequest,
    VerifyHandoffRequest,
    VerifyHandoffResponse,
)
from app.security.auth import (
    clear_seller_session_cookie,
    generate_seller_secret,
    hash_seller_secret,
    require_seller_session,
    set_seller_session_cookie,
    verify_seller_secret,
)
from app.security.crypto import (
    VaultDecryptionError,
    build_dynamic_qr_token,
    create_download_token,
    decrypt_text_b64,
    encrypt_text_b64,
    generate_delivery_pin,
    generate_protected_totp_secret,
    hash_delivery_pin,
    verify_delivery_pin,
    verify_download_token,
    verify_dynamic_qr_token,
)
from app.security.forensics import (
    append_audit_event,
    verify_deal_chain,
)
from app.security.webhooks import sign_standard_webhook
from app.services.files import (
    FileValidationError,
    purge_deal_files,
    seal_uploaded_file,
    unseal_vault_file,
)
from app.services.pey_client import (
    PeyClientError,
    create_codi_charge,
    encode_payment_amount,
)
from app.services.sse import deal_event_bus
from app.routes.webhooks import (
    get_webhook_secret,
    process_verified_payment_webhook,
)


router = APIRouter(
    prefix="/api/deals",
    tags=["deals"],
)

NO_STORE = "no-store, private"
MAX_PIN_ATTEMPTS = 5

UNPAID_STATES = (
    DealStatus.CREATED,
    DealStatus.PENDING_PAYMENT,
)

# Serializacion local para SQLite y despliegue de un worker.
# PostgreSQL utiliza adicionalmente SELECT FOR UPDATE.
mutation_lock = RLock()


# ============================================================
# Helpers
# ============================================================

def _origin(value: str) -> tuple[str, str, int] | None:
    try:
        parsed = urlsplit(value)

        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None

        port = parsed.port or (
            443 if parsed.scheme == "https" else 80
        )

        return (
            parsed.scheme,
            parsed.hostname.lower(),
            port,
        )

    except ValueError:
        return None


def verify_same_origin(request: Request) -> None:
    if request.method not in {
        "POST", "PUT", "PATCH", "DELETE"
    }:
        return

    supplied = request.headers.get("origin")

    if supplied is None:
        supplied = request.headers.get("referer")

    allowed = {_origin(settings.APP_BASE_URL)}

    if not settings.is_production:
        allowed.add(_origin(str(request.base_url)))

    allowed.discard(None)

    if supplied is not None:
        if _origin(supplied) in allowed:
            return

        raise HTTPException(
            status_code=403,
            detail="Lacre: origen de solicitud no autorizado.",
        )

    if (
        request.headers.get("x-lacre-csrf") == "1"
        and request.headers.get("sec-fetch-site")
        != "cross-site"
    ):
        return

    raise HTTPException(
        status_code=403,
        detail="Lacre: verificacion CSRF requerida.",
    )


def _get_deal(
    db: Session,
    deal_id: str,
    *,
    lock: bool = False,
) -> Deal:

    if not re.fullmatch(r"[0-9a-f]{32}", deal_id):
        raise HTTPException(
            status_code=404,
            detail="Lacre: trato no encontrado.",
        )

    statement = select(Deal).where(Deal.id == deal_id)

    if lock:
        statement = statement.with_for_update()

    deal = db.scalar(
        statement.execution_options(populate_existing=True)
    )

    if deal is None:
        raise HTTPException(
            status_code=404,
            detail="Lacre: trato no encontrado.",
        )

    return deal


def _handoff_aad(deal_id: str) -> bytes:
    return f"lacre:handoff:v1:{deal_id}".encode("utf-8")


def _publish(deal: Deal) -> None:
    deal_event_bus.publish(
        deal.id,
        "deal_updated",
        {
            "status": deal.status.value,
            "download_count": deal.download_count,
            "files_purged": deal.files_purged,
            "pin_locked": deal.pin_locked,
        },
    )


def _audit(
    db: Session,
    deal: Deal,
    event_type: str,
    actor_role: str,
    summary: str,
    payload=None,
) -> None:
    append_audit_event(
        db,
        deal_id=deal.id,
        event_type=event_type,
        actor_role=actor_role,
        summary=summary,
        payload=payload,
    )


def _commit_and_publish(
    db: Session,
    deal: Deal,
) -> None:
    db.commit()
    _publish(deal)


def purge_if_required(
    db: Session,
    deal: Deal,
    *,
    event_type: str = "TTL_PURGED",
) -> bool:

    if (
        deal.mode != DealMode.DIGITAL_FILE
        or deal.files_purged
    ):
        return False

    eligible = (
        deal.expires_at <= utc_now()
        or deal.status == DealStatus.EXPIRED
        or deal.download_count >= deal.max_downloads
    )

    if not eligible:
        return False

    try:
        purged = purge_deal_files(deal)
    except (OSError, FileValidationError):
        return False

    if not purged:
        return False

    deal.files_purged = True

    _audit(
        db,
        deal,
        event_type,
        "SYSTEM",
        "Archivos eliminados conforme a politica de retencion.",
    )

    return True


def expire_deal_if_needed(
    db: Session,
    deal: Deal,
) -> Deal:

    now = utc_now()

    if deal.expires_at > now:
        return deal

    changed = False

    if deal.status in UNPAID_STATES:
        result = db.execute(
            update(Deal)
            .where(
                Deal.id == deal.id,
                Deal.status.in_(UNPAID_STATES),
                Deal.expires_at <= now,
            )
            .values(status=DealStatus.EXPIRED)
        )

        if result.rowcount == 1:
            db.refresh(deal)

            _audit(
                db,
                deal,
                "DEAL_EXPIRED",
                "SYSTEM",
                "Vigencia del trato agotada.",
            )

            changed = True

    if purge_if_required(db, deal):
        changed = True

    if changed:
        _commit_and_publish(db, deal)

    return deal


def _state_fields(deal: Deal) -> dict:
    active = deal.expires_at > utc_now()

    preview_url = None

    if (
        active
        and deal.mode == DealMode.DIGITAL_FILE
        and deal.preview_filename
        and not deal.files_purged
    ):
        preview_url = f"/api/deals/{deal.id}/preview"

    payment_pending = (
        active
        and deal.status == DealStatus.PENDING_PAYMENT
    )

    return {
        "id": deal.id,
        "title": deal.title,
        "description": deal.description,
        "mode": deal.mode,
        "status": deal.status,
        "amount_mxn": deal.amount_mxn,
        "currency": deal.currency,
        "original_file_sha256": deal.original_file_sha256,
        "preview_url": preview_url,
        "pey_qr_payload": (
            deal.pey_qr_payload if payment_pending else None
        ),
        "pey_payment_url": (
            deal.pey_payment_url if payment_pending else None
        ),
        "expires_at": deal.expires_at,
        "paid_at": deal.paid_at,
        "delivered_at": deal.delivered_at,
        "download_count": deal.download_count,
        "max_downloads": deal.max_downloads,
    }


def _public_view(deal: Deal) -> DealPublicView:
    fields = _state_fields(deal)

    if (
        deal.status != DealStatus.PAID
        or deal.expires_at <= utc_now()
    ):
        return DealPublicView(**fields)

    if deal.mode == DealMode.DIGITAL_FILE:
        if (
            not deal.files_purged
            and deal.download_count < deal.max_downloads
        ):
            fields["download_token"] = (
                create_download_token(deal.id)
            )

    elif not deal.pin_locked:
        try:
            package = json.loads(
                decrypt_text_b64(
                    deal.handoff_note_enc_b64,
                    deal.handoff_note_nonce_b64,
                    _handoff_aad(deal.id),
                )
            )

            token, remaining = build_dynamic_qr_token(
                deal.id,
                deal.totp_secret_b64,
            )

            fields["handoff_note"] = (
                f"{package['note']}\n\n"
                f"PIN de entrega: {package['pin']}"
            )

            fields["dynamic_qr_token"] = token
            fields["dynamic_qr_expires_in"] = remaining

        except (
            VaultDecryptionError,
            ValueError,
            KeyError,
            TypeError,
        ):
            raise HTTPException(
                status_code=500,
                detail="Lacre: no fue posible abrir el pase.",
            ) from None

    return DealPublicView(**fields)


def _read_upload(file: UploadFile) -> bytes:
    content = bytearray()

    try:
        while chunk := file.file.read(64 * 1024):
            if (
                len(content) + len(chunk)
                > settings.max_upload_bytes
            ):
                raise HTTPException(
                    status_code=413,
                    detail="Lacre: archivo demasiado grande.",
                )

            content.extend(chunk)

        if not content:
            raise HTTPException(
                status_code=400,
                detail="Lacre: archivo vacio.",
            )

        return bytes(content)

    finally:
        file.file.close()


def _charge_response(deal: Deal) -> dict:
    return {
        "deal_id": deal.id,
        "status": deal.status.value,
        "charge_id": deal.pey_charge_id,
        "qr_payload": deal.pey_qr_payload,
        "payment_url": deal.pey_payment_url,
        "simulated": bool(
            deal.pey_charge_id
            and deal.pey_charge_id.startswith("sim_")
            and not settings.is_production
        ),
    }


# ============================================================
# Creacion de tratos
# ============================================================

@router.post(
    "",
    response_model=DealCreateResponse,
    status_code=201,
)
def create_deal(
    response: Response,
    title: str = Form(..., min_length=1, max_length=120),
    mode: DealMode = Form(...),
    amount_cents: int = Form(..., ge=1, le=2147483647),
    description: str | None = Form(None, max_length=2000),
    ttl_hours: int = Form(
        settings.DEFAULT_TTL_HOURS,
        ge=1,
        le=168,
    ),
    handoff_note: str | None = Form(None, max_length=4000),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    _: None = Depends(verify_same_origin),
):
    title = title.strip()

    if not title:
        raise HTTPException(
            status_code=422,
            detail="Lacre: titulo obligatorio.",
        )

    if mode == DealMode.DIGITAL_FILE:
        if file is None or handoff_note:
            raise HTTPException(
                status_code=422,
                detail="Lacre: proporciona un archivo digital.",
            )

    elif (
        file is not None
        or not handoff_note
        or not handoff_note.strip()
    ):
        raise HTTPException(
            status_code=422,
            detail="Lacre: nota de entrega obligatoria.",
        )

    deal_id = generate_deal_id()
    seller_secret = generate_seller_secret()

    now = utc_now()

    deal = Deal(
        id=deal_id,
        title=title,
        description=description,
        mode=mode,
        status=DealStatus.CREATED,
        amount_cents=amount_cents,
        currency="MXN",
        seller_secret_hash=hash_seller_secret(
            deal_id,
            seller_secret,
        ),
        created_at=now,
        expires_at=now + timedelta(hours=ttl_hours),
    )

    sealed = False

    try:
        if mode == DealMode.DIGITAL_FILE:
            result = seal_uploaded_file(
                deal_id,
                _read_upload(file),
                file.filename or "archivo",
            )

            deal.file_uuid = result.file_uuid
            deal.preview_filename = result.preview_filename
            sealed = True

            deal.original_filename_display = (
                result.original_filename_display
            )
            deal.file_mime = result.file_mime
            deal.file_size_bytes = result.file_size_bytes
            deal.original_file_sha256 = (
                result.original_file_sha256
            )
            deal.vault_nonce_b64 = result.vault_nonce_b64

        else:
            pin = generate_delivery_pin()

            package = json.dumps(
                {
                    "note": handoff_note.strip(),
                    "pin": pin,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )

            encrypted, nonce = encrypt_text_b64(
                package,
                _handoff_aad(deal_id),
            )

            deal.handoff_note_enc_b64 = encrypted
            deal.handoff_note_nonce_b64 = nonce

            deal.delivery_pin_hash = hash_delivery_pin(
                deal_id,
                pin,
            )

            deal.totp_secret_b64 = (
                generate_protected_totp_secret(deal_id)
            )

        db.add(deal)
        db.flush()

        _audit(
            db,
            deal,
            "DEAL_CREATED",
            "SELLER",
            "Trato creado y sellado por Lacre.",
            {
                "mode": mode.value,
                "amount_cents": amount_cents,
                "currency": "MXN",
                "original_file_sha256": (
                    deal.original_file_sha256
                ),
            },
        )

        db.commit()

    except FileValidationError:
        db.rollback()

        if sealed:
            purge_deal_files(deal)

        raise HTTPException(
            status_code=400,
            detail="Lacre: archivo invalido o no permitido.",
        ) from None

    except Exception:
        db.rollback()

        if sealed:
            purge_deal_files(deal)

        raise

    set_seller_session_cookie(
        response,
        deal.id,
        deal.seller_secret_hash,
    )

    response.headers["Cache-Control"] = NO_STORE

    return DealCreateResponse(
        deal_id=deal.id,
        buyer_url=f"{settings.APP_BASE_URL}/d/{deal.id}",
        seller_url=f"{settings.APP_BASE_URL}/v/{deal.id}",
        seller_secret=seller_secret,
        status=deal.status,
        amount_mxn=deal.amount_mxn,
        expires_at=deal.expires_at,
    )


# ============================================================
# Autenticacion
# ============================================================

@router.post("/{deal_id}/seller-auth")
def seller_auth(
    deal_id: str,
    body: SellerAuthRequest,
    response: Response,
    db: Session = Depends(get_db),
    _: None = Depends(verify_same_origin),
):
    with mutation_lock:
        deal = _get_deal(db, deal_id, lock=True)

        if not verify_seller_secret(
            deal.id,
            body.seller_secret,
            deal.seller_secret_hash,
        ):
            raise HTTPException(
                status_code=401,
                detail="Lacre: credencial de vendedor invalida.",
            )

        _audit(
            db,
            deal,
            "SELLER_AUTHENTICATED",
            "SELLER",
            "Sesion de vendedor autenticada.",
        )

        db.commit()

        set_seller_session_cookie(
            response,
            deal.id,
            deal.seller_secret_hash,
        )

    response.headers["Cache-Control"] = NO_STORE

    return {"authenticated": True}


@router.post("/{deal_id}/logout")
def logout(
    deal_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    _: None = Depends(verify_same_origin),
):
    deal = _get_deal(db, deal_id)
    require_seller_session(request, deal)

    clear_seller_session_cookie(response)

    response.headers["Cache-Control"] = NO_STORE

    return {"authenticated": False}


# ============================================================
# Consultas
# ============================================================

@router.get(
    "/{deal_id}",
    response_model=DealPublicView,
)
def public_deal(
    deal_id: str,
    response: Response,
    db: Session = Depends(get_db),
):
    with mutation_lock:
        deal = _get_deal(db, deal_id, lock=True)
        expire_deal_if_needed(db, deal)

        response.headers["Cache-Control"] = NO_STORE

        return _public_view(deal)


@router.get(
    "/{deal_id}/seller",
    response_model=DealSellerView,
)
def seller_deal(
    deal_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    with mutation_lock:
        deal = _get_deal(db, deal_id, lock=True)
        require_seller_session(request, deal)

        expire_deal_if_needed(db, deal)

        response.headers["Cache-Control"] = NO_STORE

        return DealSellerView(
            **_state_fields(deal),
            pin_attempts=deal.pin_attempts,
            pin_locked=deal.pin_locked,
            files_purged=deal.files_purged,
            pey_charge_id=deal.pey_charge_id,
        )


@router.get("/{deal_id}/preview")
def preview_deal(
    deal_id: str,
    db: Session = Depends(get_db),
):
    with mutation_lock:
        deal = _get_deal(db, deal_id, lock=True)
        expire_deal_if_needed(db, deal)

        if (
            deal.mode != DealMode.DIGITAL_FILE
            or deal.files_purged
            or not deal.preview_filename
            or deal.expires_at <= utc_now()
        ):
            raise HTTPException(
                status_code=404,
                detail="Lacre: vista previa no disponible.",
            )

        root = settings.STORAGE_PREVIEWS_DIR.resolve()
        path = (root / deal.preview_filename).resolve()

        allowed_names = {
            f"{deal.file_uuid}_preview.png",
            f"{deal.file_uuid}_preview.pdf",
        }

        if (
            deal.preview_filename not in allowed_names
            or path.parent != root
            or not path.is_file()
        ):
            raise HTTPException(
                status_code=404,
                detail="Lacre: vista previa no disponible.",
            )

        mime = (
            "application/pdf"
            if path.suffix == ".pdf"
            else "image/png"
        )

        # Leer mientras el trato permanece bloqueado.
        content = path.read_bytes()

        return Response(
            content=content,
            media_type=mime,
            headers={
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, max-age=300",
                "Content-Disposition": "inline",
            },
        )


# ============================================================
# Cobros
# ============================================================

@router.post("/{deal_id}/charge")
def charge_deal(
    deal_id: str,
    db: Session = Depends(get_db),
    _: None = Depends(verify_same_origin),
):
    with mutation_lock:
        deal = _get_deal(db, deal_id, lock=True)
        expire_deal_if_needed(db, deal)

        if (
            deal.status == DealStatus.PENDING_PAYMENT
            and deal.pey_qr_payload
        ):
            return JSONResponse(
                _charge_response(deal),
                headers={"Cache-Control": NO_STORE},
            )

        if (
            deal.status != DealStatus.CREATED
            or deal.expires_at <= utc_now()
        ):
            raise HTTPException(
                status_code=409,
                detail="Lacre: el trato no admite nuevos cobros.",
            )

        try:
            charge = create_codi_charge(deal)
        except PeyClientError:
            raise HTTPException(
                status_code=502,
                detail="Lacre: proveedor de pagos no disponible.",
            ) from None

        if (
            not charge.charge_id
            or len(charge.charge_id) > 128
            or not charge.qr_payload
            or (
                charge.payment_url
                and len(charge.payment_url) > 2048
            )
        ):
            raise HTTPException(
                status_code=502,
                detail="Lacre: respuesta de cobro invalida.",
            )

        result = db.execute(
            update(Deal)
            .where(
                Deal.id == deal.id,
                Deal.status == DealStatus.CREATED,
                Deal.expires_at > utc_now(),
            )
            .values(
                status=DealStatus.PENDING_PAYMENT,
                pey_charge_id=charge.charge_id,
                pey_qr_payload=charge.qr_payload,
                pey_payment_url=charge.payment_url,
            )
        )

        if result.rowcount != 1:
            db.rollback()

            raise HTTPException(
                status_code=409,
                detail="Lacre: el estado del trato cambio.",
            )

        db.refresh(deal)

        _audit(
            db,
            deal,
            "CHARGE_CREATED",
            "SYSTEM",
            "Solicitud de cobro generada.",
            {
                "charge_id": charge.charge_id,
                "amount_cents": deal.amount_cents,
                "simulated": charge.simulated,
            },
        )

        _commit_and_publish(db, deal)

        return JSONResponse(
            _charge_response(deal),
            headers={"Cache-Control": NO_STORE},
        )


# ============================================================
# Descarga condicional
# ============================================================

@router.get("/{deal_id}/download")
def download_deal(
    deal_id: str,
    token: str = "",
    db: Session = Depends(get_db),
):
    if not verify_download_token(token, deal_id):
        raise HTTPException(
            status_code=403,
            detail="Lacre: token de descarga invalido.",
        )

    with mutation_lock:
        deal = _get_deal(db, deal_id, lock=True)
        expire_deal_if_needed(db, deal)

        if (
            deal.mode != DealMode.DIGITAL_FILE
            or deal.status != DealStatus.PAID
            or deal.files_purged
            or deal.expires_at <= utc_now()
        ):
            raise HTTPException(
                status_code=403,
                detail="Lacre: descarga no autorizada.",
            )

        result = db.execute(
            update(Deal)
            .where(
                Deal.id == deal.id,
                Deal.status == DealStatus.PAID,
                Deal.files_purged.is_(False),
                Deal.expires_at > utc_now(),
                Deal.download_count < Deal.max_downloads,
            )
            .values(
                download_count=Deal.download_count + 1
            )
        )

        if result.rowcount != 1:
            db.rollback()

            raise HTTPException(
                status_code=403,
                detail="Lacre: limite de descargas alcanzado.",
            )

        db.refresh(deal)

        try:
            content = unseal_vault_file(deal)
        except (
            FileValidationError,
            VaultDecryptionError,
            OSError,
        ):
            db.rollback()

            raise HTTPException(
                status_code=500,
                detail="Lacre: archivo original no disponible.",
            ) from None

        _audit(
            db,
            deal,
            "FILE_DOWNLOADED",
            "BUYER",
            "Descarga autorizada del archivo original.",
            {
                "download_count": deal.download_count,
                "original_file_sha256": (
                    deal.original_file_sha256
                ),
            },
        )

        # Confirmar primero la descarga autorizada.
        _commit_and_publish(db, deal)

        if deal.download_count >= deal.max_downloads:
            deal = _get_deal(db, deal_id, lock=True)

            if purge_if_required(
                db,
                deal,
                event_type="FILES_PURGED",
            ):
                _commit_and_publish(db, deal)

        filename = (
            deal.original_filename_display or "archivo"
        )

        encoded_filename = quote(filename, safe="")

        return Response(
            content=content,
            media_type=deal.file_mime,
            headers={
                "Content-Disposition": (
                    "attachment; "
                    f"filename*=UTF-8''{encoded_filename}"
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": NO_STORE,
            },
        )


# ============================================================
# Entrega fisica
# ============================================================

@router.post(
    "/{deal_id}/verify-handoff",
    response_model=VerifyHandoffResponse,
)
def verify_handoff(
    deal_id: str,
    body: VerifyHandoffRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    _: None = Depends(verify_same_origin),
):
    with mutation_lock:
        deal = _get_deal(db, deal_id, lock=True)
        require_seller_session(request, deal)

        expire_deal_if_needed(db, deal)

        if deal.mode != DealMode.PHYSICAL_HANDOFF:
            raise HTTPException(
                status_code=409,
                detail="Lacre: modalidad de entrega incorrecta.",
            )

        if deal.status == DealStatus.DELIVERED:
            raise HTTPException(
                status_code=409,
                detail="Lacre: este pase ya fue canjeado.",
            )

        if (
            deal.status != DealStatus.PAID
            or deal.expires_at <= utc_now()
        ):
            raise HTTPException(
                status_code=409,
                detail="Lacre: entrega no autorizada.",
            )

        if deal.pin_locked:
            raise HTTPException(
                status_code=423,
                detail="Lacre: pase bloqueado por seguridad.",
            )

        if body.pin is not None:
            valid = verify_delivery_pin(
                deal.id,
                body.pin,
                deal.delivery_pin_hash,
            )

        else:
            valid = verify_dynamic_qr_token(
                deal.id,
                deal.totp_secret_b64,
                body.qr_token,
            )

        if not valid:
            result = db.execute(
                update(Deal)
                .where(
                    Deal.id == deal.id,
                    Deal.status == DealStatus.PAID,
                    Deal.pin_locked.is_(False),
                    Deal.expires_at > utc_now(),
                )
                .values(
                    pin_attempts=Deal.pin_attempts + 1,
                    pin_locked=case(
                        (
                            Deal.pin_attempts + 1
                            >= MAX_PIN_ATTEMPTS,
                            True,
                        ),
                        else_=False,
                    ),
                )
            )

            if result.rowcount != 1:
                db.rollback()

                raise HTTPException(
                    status_code=409,
                    detail="Lacre: estado del pase modificado.",
                )

            db.refresh(deal)

            _audit(
                db,
                deal,
                "HANDOFF_VERIFICATION_FAILED",
                "SELLER",
                "Intento de verificacion incorrecto.",
                {
                    "attempts": deal.pin_attempts,
                    "locked": deal.pin_locked,
                },
            )

            _commit_and_publish(db, deal)

            raise HTTPException(
                status_code=423 if deal.pin_locked else 403,
                detail=(
                    "Lacre: pase bloqueado por seguridad."
                    if deal.pin_locked
                    else "Lacre: PIN o QR incorrecto."
                ),
            )

        now = utc_now()

        result = db.execute(
            update(Deal)
            .where(
                Deal.id == deal.id,
                Deal.status == DealStatus.PAID,
                Deal.pin_locked.is_(False),
                Deal.expires_at > now,
            )
            .values(
                status=DealStatus.DELIVERED,
                delivered_at=now,
            )
        )

        if result.rowcount != 1:
            db.rollback()

            raise HTTPException(
                status_code=409,
                detail="Lacre: este pase ya no es canjeable.",
            )

        db.refresh(deal)

        _audit(
            db,
            deal,
            "HANDOFF_DELIVERED",
            "SELLER",
            "Entrega fisica verificada y canjeada.",
            {
                "method": (
                    "PIN" if body.pin is not None else "QR"
                )
            },
        )

        _commit_and_publish(db, deal)

        response.headers["Cache-Control"] = NO_STORE

        return VerifyHandoffResponse(
            verified=True,
            status=deal.status,
            delivered_at=deal.delivered_at,
            message="Lacre: entrega verificada correctamente.",
        )


# ============================================================
# Evidencia forense
# ============================================================

@router.get("/{deal_id}/forensics")
def deal_forensics(
    deal_id: str,
    response: Response,
    db: Session = Depends(get_db),
):
    deal = _get_deal(db, deal_id)

    response.headers["Cache-Control"] = NO_STORE

    return verify_deal_chain(db, deal)


@router.get("/{deal_id}/forensics/certificate")
def forensic_certificate(
    deal_id: str,
    db: Session = Depends(get_db),
):
    deal = _get_deal(db, deal_id)
    report = verify_deal_chain(db, deal)

    return Response(
        content=report.model_dump_json(indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": (
                "attachment; "
                f'filename="lacre-certificado-{deal.id[:8]}.json"'
            ),
            "Cache-Control": NO_STORE,
            "X-Content-Type-Options": "nosniff",
        },
    )


# ============================================================
# Server-Sent Events
# ============================================================

@router.get("/{deal_id}/events")
def deal_events(
    deal_id: str,
    db: Session = Depends(get_db),
):
    _get_deal(db, deal_id)

    # No mantener una transaccion abierta durante el stream.
    db.close()

    return StreamingResponse(
        deal_event_bus.event_stream(deal_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store",
            "X-Accel-Buffering": "no",
        },
    )


# ============================================================
# Simulador local
# ============================================================

@router.post("/{deal_id}/simulate-paid")
def simulate_paid(
    deal_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    if (
        settings.is_production
        or not settings.ALLOW_LOCAL_SIMULATOR
    ):
        raise HTTPException(
            status_code=404,
            detail="Lacre: recurso no encontrado.",
        )

    verify_same_origin(request)

    with mutation_lock:
        deal = _get_deal(db, deal_id, lock=True)
        expire_deal_if_needed(db, deal)

        if (
            deal.status not in {
                DealStatus.PENDING_PAYMENT,
                DealStatus.PAID,
            }
            or not deal.pey_charge_id
            or not deal.pey_charge_id.startswith("sim_")
        ):
            raise HTTPException(
                status_code=409,
                detail="Lacre: cobro simulado no disponible.",
            )

        raw_body = encode_payment_amount(
            {
                "type": "codi.qr.payment_received",
                "transactionId": f"sim_pay_{deal.id}",
                "codiQrId": deal.pey_charge_id,
                "apiKeyId": "sim_local",
                "concept": f"Lacre - {deal.id}",
                "datePaid": int(utc_now().timestamp()),
                "numRef": "0",
                "metadata": {},
            },
            deal.amount_cents,
        )

        headers = sign_standard_webhook(
            raw_body,
            get_webhook_secret(),
            webhook_id=f"sim_evt_{deal.id}",
        )

        result = process_verified_payment_webhook(
            db,
            raw_body,
            headers,
        )

        return JSONResponse(
            result,
            headers={"Cache-Control": NO_STORE},
        )
