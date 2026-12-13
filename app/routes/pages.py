from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
)
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.config import APP_DIR, settings
from app.database import get_db
from app.models import Deal
from app.security.auth import verify_seller_session_cookie


router = APIRouter(tags=["pages"])

templates = Jinja2Templates(
    directory=str(APP_DIR / "templates")
)


def _template_context(**kwargs) -> dict:
    return {
        "app_name": settings.APP_NAME,
        "tagline": settings.APP_TAGLINE,
        "simulator_enabled": (
            settings.ALLOW_LOCAL_SIMULATOR
            and not settings.is_production
        ),
        **kwargs,
    }


def _find_deal(
    db: Session,
    deal_id: str,
) -> Deal:

    deal = db.get(Deal, deal_id)

    if deal is None:
        raise HTTPException(
            status_code=404,
            detail="Lacre: trato no encontrado.",
        )

    return deal


@router.get("/", include_in_schema=False)
def index_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context=_template_context(),
        headers={
            "Cache-Control": "no-store, private",
        },
    )


@router.get(
    "/d/{deal_id}",
    include_in_schema=False,
)
def buyer_page(
    deal_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    deal = _find_deal(db, deal_id)

    return templates.TemplateResponse(
        request=request,
        name="buyer.html",
        context=_template_context(
            deal_id=deal.id,
            deal_title=deal.title,
        ),
        headers={
            "Cache-Control": "no-store, private",
        },
    )


@router.get(
    "/v/{deal_id}",
    include_in_schema=False,
)
def seller_page(
    deal_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    deal = _find_deal(db, deal_id)

    cookie = request.cookies.get(
        settings.SELLER_COOKIE_NAME
    )

    authenticated = bool(
        cookie
        and verify_seller_session_cookie(
            cookie,
            deal.id,
            deal.seller_secret_hash,
        )
    )

    return templates.TemplateResponse(
        request=request,
        name="seller.html",
        context=_template_context(
            deal_id=deal.id,
            deal_title=deal.title,
            seller_authenticated=authenticated,
        ),
        headers={
            "Cache-Control": "no-store, private",
        },
    )