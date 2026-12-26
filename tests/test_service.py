import base64
import io
import json
import zipfile
from datetime import datetime, timezone

import httpx
from fastapi.testclient import TestClient

from seedsmith.github import GitHub, GitHubError
from seedsmith.planner import NothingToChange, Plan, PlannerError
from seedsmith.service import create_app
from seedsmith.spec import ChangeSpec

TOKEN = "test-token"
AUTH = {"X-Access-Token": TOKEN}
BODY = {"request": "no villages", "seed": 12345}
CHECK = "0123456789abcdef0123456789abcdef"


class FakePlanner:
    api_key, model = "k", "fake-model"

    def __init__(self, error: Exception = None, changes=None):
        self.error = error
        self.changes = changes or [{"op": "remove", "structure": "village"}]

    def plan(self, request, seed):
        if self.error:
            raise self.error
        spec = ChangeSpec.model_validate({"seed": seed, "changes": self.changes})
        return Plan(spec=spec, model=self.model, latency_s=0.1, cost_usd=0.0001)


class FakeGitHub:
    token, repo = "gh", "owner/repo"

    def __init__(self, start_error=None):
        self.started, self.start_error = [], start_error

    def start(self, check_id, spec_json):
        if self.start_error:
            raise self.start_error
        self.started.append((check_id, json.loads(spec_json)))

    def status(self, check_id):
        return {"id": check_id, "status": "running"}


def client(planner=None, github=None, **kwargs) -> TestClient:
    return TestClient(create_app(**{"access_token": TOKEN, "planner": planner or FakePlanner(),
                                    "github": github or FakeGitHub(), **kwargs}))


def test_page_is_html_without_a_token():
    r = client().get("/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "<title>Seedsmith</title>" in r.text


def test_healthz_needs_no_token():
    r = client().get("/healthz")
    assert r.status_code == 200
    assert r.json()["access_token_required"] is True


def test_changes_without_token_is_401_even_without_a_body():
    c = client()
    assert c.post("/changes").status_code == 401
    assert c.post("/changes", json=BODY).status_code == 401
    assert c.get(f"/checks/{CHECK}").status_code == 401


def test_changes_with_wrong_token_is_401():
    assert client().post("/changes", json=BODY, headers={"X-Access-Token": "wrong"}).status_code == 401


def test_no_server_token_fails_closed():
    assert client(access_token="").post("/changes", json=BODY, headers={"X-Access-Token": ""}).status_code == 503


def test_change_returns_spec_zip_and_starts_the_check():
    gh = FakeGitHub()
    r = client(github=gh).post("/changes", json=BODY, headers=AUTH)
    assert r.status_code == 200
    out = r.json()
    assert out["spec"] == {"seed": 12345, "changes": [{"structure": "village", "op": "remove"}]}
    names = zipfile.ZipFile(io.BytesIO(base64.b64decode(out["zip_base64"]))).namelist()
    assert "pack.mcmeta" in names and len(names) == 6
    assert out["check"]["status"] == "started"
    assert gh.started == [(out["check"]["id"], out["spec"])]


def test_check_start_failure_still_returns_the_pack():
    r = client(github=FakeGitHub(start_error=GitHubError("GitHub returned 401"))).post("/changes", json=BODY, headers=AUTH)
    assert r.status_code == 200
    assert r.json()["check"]["status"] == "error" and "401" in r.json()["check"]["detail"]
    assert r.json()["zip_bytes"] > 0


def test_planner_errors_map_to_clear_codes():
    assert client(FakePlanner(NothingToChange("nothing"))).post("/changes", json=BODY, headers=AUTH).status_code == 422
    r = client(FakePlanner(PlannerError("model down"))).post("/changes", json=BODY, headers=AUTH)
    assert r.status_code == 502 and "model down" in r.json()["detail"]


def test_rate_limit_is_429():
    c = client(rate_limit_per_min=2)
    codes = [c.post("/changes", json=BODY, headers=AUTH).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_spent_budget_is_503():
    assert client(daily_budget_usd=0).post("/changes", json=BODY, headers=AUTH).status_code == 503


def test_bad_check_id_is_404():
    r = client().get("/checks/not-a-hex-id", headers=AUTH)
    assert r.status_code == 404 and r.json()["detail"] == "unknown check id"


# --- seedsmith.github against a fake GitHub API

def fake_github(runs, artifacts=None, verdict=None, pack=None):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/runs"):
            return httpx.Response(200, json={"workflow_runs": runs})
        if path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": artifacts or []})
        if path.endswith("/zip"):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("verdict.json", json.dumps(verdict))
                if pack is not None:
                    z.writestr("build/pack.zip", pack)
            return httpx.Response(200, content=buf.getvalue())
        return httpx.Response(404)

    return GitHub(token="t", repo="o/r", client=httpx.Client(transport=httpx.MockTransport(handler)))


def run(status="completed", conclusion="success", created="2026-12-26T20:00:00Z"):
    return {"id": 7, "display_title": f"check {CHECK}", "status": status, "conclusion": conclusion,
            "html_url": "https://github.com/o/r/actions/runs/7", "created_at": created}


def test_failed_job_without_verdict_is_a_clear_error():
    out = fake_github([run(conclusion="failure")]).status(CHECK)
    assert out["status"] == "error"
    assert "conclusion 'failure'" in out["detail"] and out["run_url"].endswith("/7")


def test_failed_change_reports_failed_with_the_verdict():
    gh = fake_github([run(conclusion="failure")], [{"id": 3, "name": "check-7"}], {"pass": False, "changes": []})
    out = gh.status(CHECK)
    assert out["status"] == "failed" and out["verdict"]["pass"] is False


def test_passed_check():
    out = fake_github([run()], [{"id": 3, "name": "check-7"}], {"pass": True, "changes": []}).status(CHECK)
    assert out["status"] == "passed"


def test_no_run_yet_is_queued_and_a_stuck_run_times_out():
    assert fake_github([]).status(CHECK)["status"] == "queued"
    stuck = fake_github([run(status="in_progress")])
    assert stuck.status(CHECK, now=datetime(2026, 12, 26, 20, 10, tzinfo=timezone.utc))["status"] == "running"
    late = stuck.status(CHECK, now=datetime(2026, 12, 26, 21, 0, tzinfo=timezone.utc))
    assert late["status"] == "error" and "60 minutes" in late["detail"]


def test_github_http_error_is_raised_not_swallowed():
    def handler(request):
        return httpx.Response(403, text="Resource not accessible by personal access token")

    gh = GitHub(token="t", repo="o/r", client=httpx.Client(transport=httpx.MockTransport(handler)))
    try:
        gh.status(CHECK)
        raise AssertionError("expected GitHubError")
    except GitHubError as e:
        assert "403" in str(e)


def test_spawn_plan_has_no_zip_until_the_check():
    planner = FakePlanner(changes=[{"op": "spawn_biome", "biome": "minecraft:cherry_grove"},
                                   {"op": "remove", "structure": "village"}])
    gh = FakeGitHub()
    out = client(planner=planner, github=gh).post("/changes", json=BODY, headers=AUTH).json()
    assert out["zip_base64"] is None and out["zip_bytes"] is None
    assert out["check"]["status"] == "started"
    assert gh.started[0][1]["changes"][0] == {"op": "spawn_biome", "biome": "minecraft:cherry_grove"}


def test_verdict_carries_the_pack_from_the_artifact():
    gh = fake_github([run()], [{"id": 3, "name": "check-7"}], {"pass": True, "changes": []}, pack=b"PK-bytes")
    out = gh.status(CHECK)
    assert base64.b64decode(out["verdict"]["pack_base64"]) == b"PK-bytes"


def test_map_files_are_served_without_a_token(tmp_path):
    (tmp_path / "cubiomes.wasm").write_bytes(b"\0asm")
    c = client(map_dir=tmp_path)
    r = c.get("/map/cubiomes.wasm")
    assert r.status_code == 200 and r.headers["content-type"] == "application/wasm" and r.content == b"\0asm"
    assert c.get("/map/missing.js").status_code == 404


def test_changes_return_what_the_map_needs():
    planner = FakePlanner(changes=[{"op": "clear_radius", "structure": "village", "radius": 1000},
                                   {"op": "respace", "structure": "ocean_monument", "spacing": 23, "separation": 4},
                                   {"op": "add", "structure": "ancient_city", "biomes": ["minecraft:plains"]},
                                   {"op": "remove", "structure": "buried_treasure"}])
    m = client(planner=planner).post("/changes", json=BODY, headers=AUTH).json()["map"]
    assert m["village"]["op"] == "clear_radius" and m["village"]["radius"] == 1000
    assert (m["village"]["placement"]["spacing"], m["village"]["placement"]["separation"]) == (72, 17)  # DECISIONS.md
    assert m["ocean_monument"]["placement"]["spacing"] == 23 and m["ocean_monument"]["placement"]["spread_type"] == "triangular"
    assert m["ancient_city"] == {"op": "add", "biomes": ["minecraft:plains"]}
    assert m["buried_treasure"] == {"op": "remove"}
