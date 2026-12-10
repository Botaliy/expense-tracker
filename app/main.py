import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.responses import FileResponse
from starlette.middleware.sessions import SessionMiddleware
from starlette.staticfiles import StaticFiles

from app.config import BASE_DIR, get_settings
from app import database
from app.database import init_db
from app.receipts import fail_interrupted_receipts
from app.routers import (
    ask,
    auth,
    bank,
    budgets,
    challenges,
    dashboard,
    forecast,
    goals,
    more,
    perf,
    prices,
    recap,
    receipts,
    recurring,
    report,
    search,
    shopping,
    usage,
    whatif,
)

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with database.SessionLocal() as db:
        fail_interrupted_receipts(db)
    yield


app = FastAPI(title="Expense Tracker", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key)


# How long the app took, for the browser's timing report (base.html, /perf).
@app.middleware("http")
async def server_timing(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["Server-Timing"] = f"app;dur={(time.perf_counter() - start) * 1000:.1f}"
    return response


# Pages are never reused from the browser's cache: going back to the feed
# after editing a receipt must show the edit.
@app.middleware("http")
async def no_store_pages(request: Request, call_next):
    response = await call_next(request)
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# Forms posted by base.html's script via fetch get the redirect target as a
# header: fetch would follow it itself and drop its #anchor (the new feed row).
@app.middleware("http")
async def redirect_for_fetch(request: Request, call_next):
    response = await call_next(request)
    if request.headers.get("X-Page-Form") and 300 <= response.status_code < 400:
        return Response(status_code=204, headers={"X-Location": response.headers["location"]})
    return response

app.mount("/uploads", StaticFiles(directory=str(settings.upload_path)), name="uploads")
STATIC_DIR = BASE_DIR / "app" / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# At the root, not under /static: a service worker only controls pages below its own path.
@app.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(STATIC_DIR / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})

app.include_router(auth.router)
app.include_router(receipts.router)
app.include_router(dashboard.router)
app.include_router(search.router)
app.include_router(usage.router)
app.include_router(forecast.router)
app.include_router(more.router)
app.include_router(perf.router)
app.include_router(bank.router)
app.include_router(budgets.router)
app.include_router(goals.router)
app.include_router(challenges.router)
app.include_router(recap.router)
app.include_router(report.router)
app.include_router(report.public_router)
app.include_router(whatif.router)
app.include_router(prices.router)
app.include_router(recurring.router)
app.include_router(shopping.router)
app.include_router(ask.router)
