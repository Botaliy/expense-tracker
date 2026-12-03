from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app import recap, report
from app.auth import get_current_user
from app.database import get_db
from app.templating import templates

router = APIRouter(dependencies=[Depends(get_current_user)])
# The share link: no login, one month, read-only.
public_router = APIRouter()


def _page(request: Request, db: Session, p: recap.Period, public: bool, **extra) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "report.html",
        {"p": p, "r": report.build(db, p), "public": public, **extra},
    )


@router.get("/report", response_class=HTMLResponse)
def report_page(request: Request, month: str | None = Query(default=None), db: Session = Depends(get_db)):
    p = report.month_period(month)
    return _page(request, db, p, public=False, nav=recap.nav(p), links=report.links(db, p.key), share_days=report.SHARE_DAYS)


@router.post("/report/annual")
def toggle_annual(
    month: str = Form(...), product: str = Form(...), annual: bool = Form(False), db: Session = Depends(get_db)
):
    report.set_annual(db, product, annual)
    return RedirectResponse(url=f"/report?month={report.month_period(month).key}#annual", status_code=303)


@router.post("/report/share")
def share(month: str = Form(...), db: Session = Depends(get_db)):
    p = report.month_period(month)
    report.create_link(db, p.key)
    return RedirectResponse(url=f"/report?month={p.key}#share", status_code=303)


@router.post("/report/share/{link_id}/delete")
def unshare(link_id: int, month: str = Form(...), db: Session = Depends(get_db)):
    report.revoke(db, link_id)
    return RedirectResponse(url=f"/report?month={report.month_period(month).key}#share", status_code=303)


@public_router.get("/r/{token}", response_class=HTMLResponse)
def shared_report(request: Request, token: str, db: Session = Depends(get_db)):
    link = report.find(db, token)
    if link is None:
        raise HTTPException(status_code=404, detail="Ссылка не найдена или истекла")
    response = _page(request, db, report.month_period(link.month), public=True)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
