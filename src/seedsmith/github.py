"""Start server checks in GitHub Actions and read their verdicts.

A check is one run of .github/workflows/check.yml, started with workflow_dispatch. The service
gives each check an id. The workflow puts it in the run name ("check <id>"), so the run can be
found again without any state in the service, which Render loses on every sleep.

Settings: GITHUB_TOKEN (fine-grained, actions read and write on this repo only) and
GITHUB_REPO (default below).
"""
import base64
import io
import json
import os
import re
import zipfile
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx

API = "https://api.github.com"
DEFAULT_REPO = "AnkitGole007/SeedSmith"
WORKFLOW = "check.yml"
CHECK_ID = re.compile(r"[0-9a-f]{32}")
TIMEOUT_MIN = 40  # the job has timeout-minutes 30, plus time in the queue


class GitHubError(RuntimeError):
    """GitHub refused or failed a call"""


class GitHub:
    def __init__(self, token: Optional[str] = None, repo: Optional[str] = None,
                 client: Optional[httpx.Client] = None, ref: str = "main") -> None:
        self.token = os.environ.get("GITHUB_TOKEN", "") if token is None else token
        self.repo = repo or os.environ.get("GITHUB_REPO", DEFAULT_REPO)
        self.client = client or httpx.Client(timeout=15.0, follow_redirects=True)
        self.ref = ref

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        if not self.token:
            raise GitHubError("GITHUB_TOKEN is not set")
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28"}
        try:
            r = self.client.request(method, f"{API}{path}", headers=headers, **kwargs)
        except httpx.TransportError as e:
            raise GitHubError(f"GitHub unreachable: {e!r}") from e
        if r.status_code >= 400:
            raise GitHubError(f"GitHub returned {r.status_code} for {method} {path}: {r.text[:200]}")
        return r

    def start(self, check_id: str, spec_json: str) -> None:
        self._call("POST", f"/repos/{self.repo}/actions/workflows/{WORKFLOW}/dispatches",
                   json={"ref": self.ref, "inputs": {"check_id": check_id, "spec_json": spec_json}})

    def find_run(self, check_id: str) -> Optional[Dict[str, Any]]:
        runs = self._call("GET", f"/repos/{self.repo}/actions/workflows/{WORKFLOW}/runs",
                          params={"event": "workflow_dispatch", "per_page": 50}).json()["workflow_runs"]
        return next((r for r in runs if r.get("display_title") == f"check {check_id}"), None)

    def verdict(self, run_id: int) -> Optional[Dict[str, Any]]:
        arts = self._call("GET", f"/repos/{self.repo}/actions/runs/{run_id}/artifacts").json()["artifacts"]
        art = next((a for a in arts if a["name"] == f"check-{run_id}"), None)
        if art is None:
            return None
        # httpx drops the Authorization header when the download redirects to another host
        data = self._call("GET", f"/repos/{self.repo}/actions/artifacts/{art['id']}/zip").content
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if "verdict.json" not in z.namelist():
                return None
            result: Dict[str, Any] = json.loads(z.read("verdict.json"))
            if "build/pack.zip" in z.namelist():  # a spawn_biome pack is complete only after the check
                result["pack_base64"] = base64.b64encode(z.read("build/pack.zip")).decode("ascii")
            return result

    def status(self, check_id: str, now: Optional[datetime] = None) -> Dict[str, Any]:
        """One answer per call, never a wait: queued, running, passed, failed or error"""
        run = self.find_run(check_id)
        if run is None:
            return {"id": check_id, "status": "queued", "detail": "no run yet; GitHub can take a minute to start it"}
        out: Dict[str, Any] = {"id": check_id, "run_url": run["html_url"]}
        if run["status"] != "completed":
            started = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
            minutes = ((now or datetime.now(timezone.utc)) - started).total_seconds() / 60
            if minutes > TIMEOUT_MIN:
                return {**out, "status": "error", "detail": f"the run has not finished after {minutes:.0f} minutes"}
            return {**out, "status": "running" if run["status"] == "in_progress" else "queued"}
        verdict = self.verdict(run["id"])
        if verdict is None:
            return {**out, "status": "error",
                    "detail": f"the check job ended with conclusion {run['conclusion']!r} and wrote no verdict"}
        return {**out, "status": "passed" if verdict["pass"] else "failed", "verdict": verdict}
