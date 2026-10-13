from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import challenges, whatif
from app.auth import get_current_user
from app.categories import CATEGORIES
from app.database import get_db
from app.templating import templates

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("/whatif", response_class=HTMLResponse)
def whatif_page(
    request: Request,
    target: str | None = Query(default=None),  # "category:Кафе/рестораны", "product:…", "store:…"
    cut: int = Query(default=100),
    db: Session = Depends(get_db),
):
    result = None
    if target:
        kind, _, name = target.partition(":")
        if kind in whatif.KINDS and name and cut in whatif.CUTS:
            result = whatif.scenario(db, kind, name, cut)
    return templates.TemplateResponse(
        request,
        "whatif.html",
        {
            "result": result,
            "target": target,
            "cut": cut,
            "cuts": whatif.CUTS,
            "ideas": whatif.ideas(db),
            "categories": CATEGORIES,
            "products": challenges.product_choices(db),
            "stores": whatif.stores(db),
        },
    )
