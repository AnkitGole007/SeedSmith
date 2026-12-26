"""HTTP API for Seedsmith.

    GET  /healthz   -> liveness and guard settings, no token
    POST /changes   -> needs X-Access-Token; 501 until Milestone 5 wires the planner and builder

Guards, all set by environment variables:
    ACCESS_TOKEN        required. POST /changes needs header X-Access-Token with this value.
                        If unset, POST /changes returns 503 (fail closed).
    RATE_LIMIT_PER_MIN  POST /changes calls per minute across all callers (default 20)
    DAILY_BUDGET_USD    model spend per UTC day before POST /changes returns 503 (default 0.50)

Run: uvicorn seedsmith.service:app --host 0.0.0.0 --port 8000
Pattern copied from RealmWeaver-MADWE src/planner/service.py.
"""
import hmac
import logging
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, Optional

from fastapi import FastAPI, Header, HTTPException

logger = logging.getLogger(__name__)


def create_app(access_token: Optional[str] = None, rate_limit_per_min: Optional[int] = None,
               daily_budget_usd: Optional[float] = None) -> FastAPI:
    app = FastAPI(title="Seedsmith")
    token = access_token if access_token is not None else os.environ.get("ACCESS_TOKEN", "")
    rate_limit = rate_limit_per_min if rate_limit_per_min is not None else int(
        os.environ.get("RATE_LIMIT_PER_MIN", 20))
    budget = daily_budget_usd if daily_budget_usd is not None else float(
        os.environ.get("DAILY_BUDGET_USD", 0.50))
    lock = threading.Lock()  # FastAPI runs sync handlers on a thread pool
    recent_calls: Deque[float] = deque()  # ponytail: one global window per process, per-client limits need a shared store
    spend: Dict[str, Any] = {"day": "", "usd": 0.0}  # model spend for one UTC day; Milestone 4 adds to it

    def spent_today() -> float:
        today = datetime.now(timezone.utc).date().isoformat()
        if spend["day"] != today:
            spend["day"], spend["usd"] = today, 0.0
        return float(spend["usd"])

    def admit(given_token: Optional[str]) -> None:
        """Refuse the request before it spends money: no token set, wrong token, too many calls, or budget used"""
        if not token:
            raise HTTPException(status_code=503, detail="ACCESS_TOKEN is not set on the server")
        if not hmac.compare_digest(given_token or "", token):
            raise HTTPException(status_code=401, detail="missing or wrong X-Access-Token")
        with lock:
            if spent_today() >= budget:
                raise HTTPException(status_code=503, detail="daily model budget reached, try again tomorrow (UTC)")
            now = time.monotonic()
            while recent_calls and now - recent_calls[0] > 60:
                recent_calls.popleft()
            if len(recent_calls) >= rate_limit:
                raise HTTPException(status_code=429, detail=f"rate limit of {rate_limit} requests per minute",
                                    headers={"Retry-After": "60"})
            recent_calls.append(now)

    @app.get("/healthz")
    def healthz() -> Dict[str, Any]:
        with lock:
            left = round(max(0.0, budget - spent_today()), 6)
        return {"status": "ok", "access_token_required": bool(token), "budget_left_today_usd": left}

    @app.post("/changes")
    def create_change(x_access_token: Optional[str] = Header(default=None)) -> Dict[str, Any]:
        admit(x_access_token)
        raise HTTPException(status_code=501, detail="not built yet (Milestone 5)")

    return app


# This module is the service entry point: uvicorn configures only its own loggers
if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
app = create_app()
