from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import recap
from app.auth import get_current_user
from app.database import get_db
from app.templating import templates

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("/recap", response_class=HTMLResponse)
def recap_page(
    request: Request,
    period: str = Query(default="month"),
    key: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    p = recap.period(period, key)
    return templates.TemplateResponse(
        request,
        "recap.html",
        {"p": p, "r": recap.recap(db, p), "nav": recap.nav(p), "kinds": recap.KINDS},
    )
