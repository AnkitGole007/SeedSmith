"""HTTP API for Seedsmith.

    GET  /                   -> the page (static/index.html), no token
    GET  /healthz            -> liveness and settings, no token
    GET  /map/...            -> the map's cubiomes.js and cubiomes.wasm, no token (built by the Dockerfile)
    POST /changes            {"request": "...", "seed": 12345}
                             -> ChangeSpec, datapack zip (base64) and a started server check.
                                A spawn_biome plan has zip_base64 null: its pack comes with the verdict
                                (pack_base64), because only the check finds the spawn coordinates.
                                "map" holds each changed structure's new placement or biome list.
    GET  /checks/{id}        -> queued, running, passed, failed or error, with the verdict when done

Guards, all set by environment variables:
    ACCESS_TOKEN        required. POST /changes and GET /checks need header X-Access-Token with this value.
                        If unset, they return 503 (fail closed).
    RATE_LIMIT_PER_MIN  POST /changes calls per minute across all callers (default 20)
    DAILY_BUDGET_USD    model spend per UTC day before POST /changes returns 503 (default 0.50)
Also OPENROUTER_API_KEY (planner) and GITHUB_TOKEN, GITHUB_REPO (seedsmith.github).

Run: uvicorn seedsmith.service:app --host 0.0.0.0 --port 8000
Pattern copied from RealmWeaver-MADWE src/planner/service.py.
"""
import base64
import hmac
import logging
import os
import threading
import time
import uuid
from collections import OrderedDict, deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, Optional

from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from seedsmith.datapack import map_changes, pack_files, zip_files
from seedsmith.github import CHECK_ID, GitHub, GitHubError
from seedsmith.planner import MAX_PROMPT_CHARS, NothingToChange, Planner, PlannerError
from seedsmith.spec import SpawnBiome

logger = logging.getLogger(__name__)

UNKNOWN_COST_USD = 0.001  # counted when the provider reports no cost; above every measured request
PAGE = Path(__file__).resolve().parent / "static" / "index.html"
MAP_DIR = PAGE.parent / "map"  # filled by the Dockerfile's wasm stage; absent in a plain checkout
MAX_CACHED_CHECKS = 200   # ponytail: finished verdicts cached in memory, lost on restart; GitHub keeps the source


class ChangeRequest(BaseModel):
    request: str = Field(min_length=1, max_length=MAX_PROMPT_CHARS)
    seed: int = Field(ge=-2**63, le=2**63 - 1)


def create_app(access_token: Optional[str] = None, rate_limit_per_min: Optional[int] = None,
               daily_budget_usd: Optional[float] = None, planner: Optional[Planner] = None,
               github: Optional[GitHub] = None, map_dir: Path = MAP_DIR) -> FastAPI:
    app = FastAPI(title="Seedsmith")
    app.mount("/map", StaticFiles(directory=map_dir, check_dir=False), name="map")
    planner = planner or Planner()
    github = github or GitHub()
    finished: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    token = access_token if access_token is not None else os.environ.get("ACCESS_TOKEN", "")
    rate_limit = rate_limit_per_min if rate_limit_per_min is not None else int(
        os.environ.get("RATE_LIMIT_PER_MIN", 20))
    budget = daily_budget_usd if daily_budget_usd is not None else float(
        os.environ.get("DAILY_BUDGET_USD", 0.50))
    lock = threading.Lock()  # FastAPI runs sync handlers on a thread pool
    recent_calls: Deque[float] = deque()  # ponytail: one global window per process, per-client limits need a shared store
    spend: Dict[str, Any] = {"day": "", "usd": 0.0}  # model spend for one UTC day

    def spent_today() -> float:
        today = datetime.now(timezone.utc).date().isoformat()
        if spend["day"] != today:
            spend["day"], spend["usd"] = today, 0.0
        return float(spend["usd"])

    def require_token(x_access_token: Optional[str] = Header(default=None)) -> None:
        """A dependency, so it runs before the body is validated: no token means 401, never 422"""
        if not token:
            raise HTTPException(status_code=503, detail="ACCESS_TOKEN is not set on the server")
        if not hmac.compare_digest(x_access_token or "", token):
            raise HTTPException(status_code=401, detail="missing or wrong X-Access-Token")

    def admit() -> None:
        """Refuse the request before it spends money: too many calls, no model key, or budget used"""
        if not planner.api_key:
            raise HTTPException(status_code=503, detail="no model key configured (OPENROUTER_API_KEY)")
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

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(PAGE, media_type="text/html")

    @app.get("/healthz")
    def healthz() -> Dict[str, Any]:
        with lock:
            left = round(max(0.0, budget - spent_today()), 6)
        return {"status": "ok", "access_token_required": bool(token), "budget_left_today_usd": left,
                "model": planner.model, "model_key_set": bool(planner.api_key),
                "github_token_set": bool(github.token), "github_repo": github.repo}

    def add_spend(usd: Optional[float]) -> None:
        with lock:
            spent_today()
            spend["usd"] += usd if usd is not None else UNKNOWN_COST_USD

    @app.post("/changes", dependencies=[Depends(require_token)])
    def create_change(body: ChangeRequest) -> Dict[str, Any]:
        admit()
        start = time.perf_counter()
        try:
            plan = planner.plan(body.request, seed=body.seed)
        except NothingToChange as e:
            raise HTTPException(status_code=422, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except PlannerError as e:
            logger.warning("planning failed: %s", e)
            add_spend(None)  # a failed call may still have been billed
            raise HTTPException(status_code=502, detail=f"planning failed: {e}")
        add_spend(plan.cost_usd)
        try:
            files = pack_files(plan.spec)  # also for spawn_biome plans: a clear_radius error shows here, not in CI
        except ValueError as e:  # clear_radius found no placement
            raise HTTPException(status_code=422, detail=str(e))
        pack = zip_files(files)
        pack_now = not any(isinstance(c, SpawnBiome) for c in plan.spec.changes)
        check_id = uuid.uuid4().hex
        check: Dict[str, Any] = {"id": check_id, "url": f"/checks/{check_id}"}
        try:
            github.start(check_id, plan.spec.model_dump_json())
            check["status"] = "started"
        except GitHubError as e:
            logger.warning("check not started: %s", e)
            check.update(status="error", detail=f"check not started: {e}")
        logger.info("change %s: %d change(s), model=%s cost=%s check=%s", check_id, len(plan.spec.changes),
                    plan.model, plan.cost_usd, check["status"])
        return {"request": body.request, "spec": plan.spec.model_dump(), "check": check,
                "zip_base64": base64.b64encode(pack).decode("ascii") if pack_now else None,
                "zip_bytes": len(pack) if pack_now else None,
                "map": map_changes(plan.spec, files),
                "plan": {"model": plan.model, "latency_s": plan.latency_s, "repairs": plan.repairs,
                         "token_retries": plan.token_retries, "cost_usd": plan.cost_usd},
                "total_s": round(time.perf_counter() - start, 3)}

    @app.get("/checks/{check_id}", dependencies=[Depends(require_token)])
    def get_check(check_id: str) -> Dict[str, Any]:
        if not CHECK_ID.fullmatch(check_id):
            raise HTTPException(status_code=404, detail="unknown check id")
        with lock:
            if check_id in finished:
                return finished[check_id]
        try:
            result = github.status(check_id)
        except GitHubError as e:
            raise HTTPException(status_code=502, detail=f"could not read the check: {e}")
        if result["status"] in ("passed", "failed", "error"):
            with lock:
                finished[check_id] = result
                while len(finished) > MAX_CACHED_CHECKS:
                    finished.popitem(last=False)
        return result

    return app


# This module is the service entry point: uvicorn configures only its own loggers
if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
app = create_app()
