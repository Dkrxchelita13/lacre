from __future__ import annotations

import asyncio
import logging
import os
import time

from collections import defaultdict, deque
from contextlib import asynccontextmanager, suppress
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import and_, or_, select
from starlette.concurrency import run_in_threadpool

from app.config import STATIC_DIR, settings
from app.database import SessionLocal, init_db
from app.models import Deal, DealMode, DealStatus, utc_now
from app.routes import deals, pages, webhooks
from app.services.sse import deal_event_bus


logger = logging.getLogger("lacre")

TTL_INTERVAL_SECONDS = 300
TTL_BATCH_SIZE = 100

RATE_LIMIT_ENABLED = (
    os.getenv("LACRE_RATE_LIMIT_ENABLED", "1") == "1"
)

RATE_LIMITS = {
    "create": (10, 60),
    "seller_auth": (10, 60),
    "handoff": (30, 60),
    "webhook": (300, 60),
    "charge": (30, 60),
    "simulator": (30, 60),
}

MAX_RATE_LIMIT_KEYS = 20000

rate_limit_buckets: dict[
    tuple[str, str],
    deque[float],
] = defaultdict(deque)

rate_limit_lock = Lock()

last_rate_cleanup = 0.0


# ============================================================
# Purga TTL
# ============================================================

def _purge_expired_deals() -> None:
    now = utc_now()

    with SessionLocal() as db:
        ids = db.scalars(
            select(Deal.id)
            .where(
                or_(
                    and_(
                        Deal.expires_at <= now,
                        Deal.status.in_(
                            (
                                DealStatus.CREATED,
                                DealStatus.PENDING_PAYMENT,
                            )
                        ),
                    ),
                    and_(
                        Deal.mode == DealMode.DIGITAL_FILE,
                        Deal.files_purged.is_(False),
                        or_(
                            Deal.expires_at <= now,
                            Deal.status == DealStatus.EXPIRED,
                            Deal.download_count
                            >= Deal.max_downloads,
                        ),
                    ),
                )
            )
            .order_by(Deal.expires_at.asc())
            .limit(TTL_BATCH_SIZE)
        ).all()

    for deal_id in ids:
        try:
            with deals.mutation_lock:
                with SessionLocal() as db:
                    deal = db.scalar(
                        select(Deal)
                        .where(Deal.id == deal_id)
                        .with_for_update()
                    )

                    if deal is None:
                        continue

                    deals.expire_deal_if_needed(db, deal)

                    if deals.purge_if_required(
                        db,
                        deal,
                        event_type="TTL_PURGED",
                    ):
                        db.commit()
                        deals._publish(deal)

        except Exception:
            logger.error(
                "Lacre: no fue posible completar una purga TTL."
            )


async def _ttl_purge_loop() -> None:
    while True:
        try:
            await run_in_threadpool(
                _purge_expired_deals
            )

        except asyncio.CancelledError:
            raise

        except Exception:
            logger.error(
                "Lacre: fallo temporal en tarea de retencion."
            )

        await asyncio.sleep(TTL_INTERVAL_SECONDS)


# ============================================================
# Ciclo de vida
# ============================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(init_db)

    deal_event_bus.set_loop(
        asyncio.get_running_loop()
    )

    reset_rate_limits()

    purge_task = asyncio.create_task(
        _ttl_purge_loop(),
        name="lacre-ttl-purge",
    )

    try:
        yield

    finally:
        purge_task.cancel()

        with suppress(asyncio.CancelledError):
            await purge_task

        reset_rate_limits()


app = FastAPI(
    title=settings.APP_NAME,
    description=settings.APP_TAGLINE,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None,
    openapi_url=(
        None if settings.is_production else "/openapi.json"
    ),
    lifespan=lifespan,
)


# ============================================================
# Rate limiting
# ============================================================

def reset_rate_limits() -> None:
    global last_rate_cleanup

    with rate_limit_lock:
        rate_limit_buckets.clear()
        last_rate_cleanup = 0.0


def _route_group(
    method: str,
    path: str,
) -> str | None:

    if method != "POST":
        return None

    path = path.rstrip("/")

    if path == "/api/deals":
        return "create"

    if path == "/api/webhooks/pey":
        return "webhook"

    if path.startswith("/api/deals/"):
        if path.endswith("/seller-auth"):
            return "seller_auth"

        if path.endswith("/verify-handoff"):
            return "handoff"

        if path.endswith("/charge"):
            return "charge"

        if path.endswith("/simulate-paid"):
            return "simulator"

    return None


def _rate_allowed(
    client_ip: str,
    group: str,
) -> tuple[bool, int]:

    global last_rate_cleanup

    limit, window = RATE_LIMITS[group]
    now = time.monotonic()
    key = (client_ip, group)

    with rate_limit_lock:
        if now - last_rate_cleanup >= 60:
            expired_keys = [
                item
                for item, bucket in rate_limit_buckets.items()
                if not bucket
                or bucket[-1] <= now - 60
            ]

            for item in expired_keys:
                rate_limit_buckets.pop(item, None)

            last_rate_cleanup = now

        if (
            key not in rate_limit_buckets
            and len(rate_limit_buckets)
            >= MAX_RATE_LIMIT_KEYS
        ):
            return False, 60

        bucket = rate_limit_buckets[key]

        while bucket and bucket[0] <= now - window:
            bucket.popleft()

        if len(bucket) >= limit:
            retry_after = max(
                1,
                int(window - (now - bucket[0])) + 1,
            )

            return False, retry_after

        bucket.append(now)

        return True, 0


@app.middleware("http")
async def rate_limit_middleware(
    request: Request,
    call_next,
):
    if RATE_LIMIT_ENABLED:
        group = _route_group(
            request.method,
            request.url.path,
        )

        if group is not None:
            client_ip = (
                request.client.host
                if request.client
                else "unknown"
            )

            allowed, retry_after = _rate_allowed(
                client_ip,
                group,
            )

            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": (
                            "Lacre: demasiadas solicitudes."
                        )
                    },
                    headers={
                        "Retry-After": str(retry_after),
                        "Cache-Control": "no-store",
                    },
                )

    return await call_next(request)


# ============================================================
# Security headers
# ============================================================

CSP = "; ".join(
    (
        "default-src 'self'",
        (
            "script-src 'self' "
            "https://cdn.tailwindcss.com "
            "https://cdnjs.cloudflare.com"
        ),
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "img-src 'self' data: blob:",
        "font-src 'self' data: https://fonts.gstatic.com",
        "connect-src 'self'",
        "object-src 'self'",
        "frame-src 'self' blob:",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
    )
)


@app.middleware("http")
async def security_headers_middleware(
    request: Request,
    call_next,
):
    response = await call_next(request)

    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"

    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=()"
    )

    if settings.is_production:
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000"
        )

    if (
        request.url.path.startswith("/api/")
        and "Cache-Control" not in response.headers
    ):
        response.headers["Cache-Control"] = (
            "no-store, private"
        )

    return response


# ============================================================
# Errores sin exposicion de secretos
# ============================================================

@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request,
    exc: RequestValidationError,
):
    errors = [
        {
            "field": ".".join(
                str(part)
                for part in error.get("loc", ())
            ),
            "type": error.get("type", "invalid"),
        }
        for error in exc.errors()
    ]

    return JSONResponse(
        status_code=422,
        content={
            "detail": "Lacre: datos de solicitud invalidos.",
            "errors": errors,
        },
        headers={
            "Cache-Control": "no-store",
        },
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(
    request: Request,
    exc: Exception,
):
    logger.error(
        "Lacre: error interno de procesamiento (%s).",
        type(exc).__name__,
    )

    return JSONResponse(
        status_code=500,
        content={
            "detail": "Lacre: error interno del servidor."
        },
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": CSP,
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": (
                "camera=(), microphone=(), geolocation=()"
            ),
        },
    )


# ============================================================
# Archivos estaticos y routers
# ============================================================

app.mount(
    "/static",
    StaticFiles(
        directory=str(STATIC_DIR),
        check_dir=False,
    ),
    name="static",
)

app.include_router(pages.router)
app.include_router(deals.router)
app.include_router(webhooks.router)


@app.get("/health", tags=["system"])
def health():
    return {
        "status": "ok",
        "app": settings.APP_NAME,
    }