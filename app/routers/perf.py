"""Page timings from the phone (base.html): where the time goes between a tap and the page.

Only logged, to read with ``docker compose logs app | grep perf``.
"""

import json
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from app.auth import get_current_user

router = APIRouter(dependencies=[Depends(get_current_user)])
log = logging.getLogger("uvicorn.error")


@router.post("/perf", include_in_schema=False)
async def perf(request: Request) -> Response:
    try:
        data = json.loads((await request.body())[:4096])
    except ValueError:
        return Response(status_code=204)
    log.info("perf %s", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    return Response(status_code=204)
