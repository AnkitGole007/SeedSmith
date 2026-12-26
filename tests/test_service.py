from fastapi.testclient import TestClient

from seedsmith.service import create_app

TOKEN = "test-token"


def client(**kwargs) -> TestClient:
    return TestClient(create_app(**{"access_token": TOKEN, **kwargs}))


def test_healthz_needs_no_token():
    r = client().get("/healthz")
    assert r.status_code == 200
    assert r.json()["access_token_required"] is True


def test_changes_without_token_is_401():
    assert client().post("/changes").status_code == 401


def test_changes_with_wrong_token_is_401():
    assert client().post("/changes", headers={"X-Access-Token": "wrong"}).status_code == 401


def test_changes_with_token_is_501_stub():
    assert client().post("/changes", headers={"X-Access-Token": TOKEN}).status_code == 501


def test_no_server_token_fails_closed():
    assert client(access_token="").post("/changes", headers={"X-Access-Token": ""}).status_code == 503


def test_rate_limit_is_429():
    c = client(rate_limit_per_min=2)
    codes = [c.post("/changes", headers={"X-Access-Token": TOKEN}).status_code for _ in range(3)]
    assert codes == [501, 501, 429]


def test_spent_budget_is_503():
    assert client(daily_budget_usd=0).post("/changes", headers={"X-Access-Token": TOKEN}).status_code == 503
