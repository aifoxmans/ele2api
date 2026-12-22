"""Synthetic, offline tests for passwordless managed profile sync."""
import base64
import importlib
import json
import time

import pytest
from fastapi.testclient import TestClient

from app.browser import BrowserError, CDPBrowser
from app.profile_sync import normalize_profile
from app.service import Service
from app.store import Store


def identity(uid="u-1", email="studio@example.test", version=1):
    claims = {"sub": uid, "email": email, "exp": int(time.time()) + 3600, "v": version}
    return "test." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".test"


def profile():
    return {"name": "studio", "max_concurrency": 3, "profile": {
        "firebase": {"email": "Studio@example.test", "apiKey": "sdk-test", "uid": "u-1",
                     "stsTokenManager": {"accessToken": identity(), "refreshToken": "test-refresh",
                                         "expirationTime": (int(time.time()) + 3500) * 1000}},
        "browser": {"userAgent": "test-agent", "dfp": "test-device", "cookies": [
            {"domain": ".elevenlabs.io", "name": "site", "value": "test-cookie", "httpOnly": True},
            {"domain": "elevenlabs.io.invalid", "name": "foreign", "value": "ignore-this"},
            {"domain": "elevenlabs.io", "name": "expired", "value": "ignore-this", "expires": 100}]}}}


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("ELE_API_KEY", "test-api")
    monkeypatch.setenv("ELE_ADMIN_TOKEN", "test-admin")
    monkeypatch.setenv("ELE_DATA_DIR", str(tmp_path))
    main = importlib.import_module("app.main")
    db = Store(str(tmp_path / "test.db"))
    service = Service(db)
    monkeypatch.setattr(main, "service", service)
    monkeypatch.setattr(main, "store", db)
    monkeypatch.setattr(main, "ADMIN_TOKEN", "test-admin")
    monkeypatch.setattr(service, "queue_account_login", lambda *_: pytest.fail("password login attempted"))
    yield TestClient(main.app, headers={"X-Admin-Token": "test-admin"}), service
    service.stop()


PATH = "/api/accounts/sync"


def test_profile_receipts_and_retry_do_not_expose_session(api):
    client, service = api
    body = profile()
    result = client.post(PATH, json=body)
    assert result.status_code == 200 and result.json()["status"] == "pending"
    assert result.json()["created"] and not result.json()["login_queued"]
    row = service.store.account(result.json()["account_id"], private=True)
    assert row["cookie"] == "site=test-cookie" and row["dfp"] == "test-device"
    assert row["user_agent"] == "test-agent" and row["login_email"] == "studio@example.test"
    assert not row["login_password"] and "ignore-this" not in str(row)
    assert 3400 < row["token_expires_at"] - time.time() < 3600
    assert row["refresh_token"] == "test-refresh" and row["firebase_api_key"] == "sdk-test"
    retry = client.post(PATH, json={"accounts": [body]}).json()["results"][0]
    assert not retry["created"] and retry["account_id"] == row["id"]
    assert len(service.store.accounts()) == 1
    public = client.get("/api/accounts").text + result.text + str(retry)
    for secret in ("test-refresh", "test-cookie", "test-agent", "test-device", "sdk-test",
                   "pending_profile", "studio@example.test", "access_token"):
        assert secret not in public


def test_compact_refresh_only_and_full_replacement(api):
    client, service = api
    existing = client.post(PATH, json=profile()).json()
    service.store.update_account(existing["id"], {"enabled": False, "status": "disabled"})
    body = {"name": "studio", "profile": {"session": {
        "refresh_token": "new-refresh", "firebase_api_key": "sdk-test", "token_expires_at": 2000000000}}}
    result = client.post(PATH, json=body).json()
    row = service.store.account(result["id"], private=True)
    assert result["id"] == existing["id"] and not result["enabled"] and not result["login_queued"]
    assert row["token_expires_at"] == 0 and row["refresh_token"] == "new-refresh"
    assert not row["access_token"] and not row["cookie"] and not row["dfp"]
    assert row["max_concurrency"] == 3 and row["pending_profile"] == "[]"


def test_flat_profile_and_header():
    data, cookies = normalize_profile({"profile": {"email": "studio@example.test", "accessToken": identity(),
        "firebaseApiKey": "sdk-test", "cookie": "first=a=b; second=2"}})
    assert data["token_expires_at"] > time.time() and data["login_email"] == "studio@example.test"
    assert [(c["name"], c["value"]) for c in cookies] == [("first", "a=b"), ("second", "2")]
    assert all(c["url"] == "https://elevenlabs.io/" and c["secure"] for c in cookies)


@pytest.mark.parametrize("invalid", [
    {"profile": None}, {"profile": {"cookies": {"private": "sensitive"}}},
    {"profile": {"session": {"access_token": "sensitive"}}},
    {"profile": {"firebase": {"apiKey": "key", "stsTokenManager": "sensitive"}}},
    {"profile": {"apiKey": "key", "accessToken": "sensitive", "expirationTime": 1000}},
    {"profile": {"apiKey": "key", "refreshToken": "sensitive", "password": "sensitive"}},
    {"profile": {"apiKey": "key", "refreshToken": "sensitive"}, "password": "sensitive"},
    {"profile": {"apiKey": "key", "refreshToken": "sensitive", "cookie": "name=bad\r\n"}},
    {"profile": {"apiKey": "key", "accessToken": identity(), "email": "different@example.test"}},
])
def test_bad_profile_rejected_without_publication(api, invalid):
    client, service = api
    response = client.post(PATH, json={"name": "studio", **invalid})
    assert response.status_code == 422
    assert "sensitive" not in response.text and not service.store.accounts()


def test_same_name_different_uid_cannot_replace_saved_profile(api):
    client, service = api
    body = profile()
    client.post(PATH, json=body)
    user = body["profile"]["firebase"]
    user["uid"] = "another"
    user["stsTokenManager"]["accessToken"] = identity(uid="another")
    assert client.post(PATH, json=body).status_code == 409


def test_restore_even_with_existing_tab_once_and_keep_pending_until_checked(api, monkeypatch):
    client, service = api
    body = profile()
    receipt = client.post(PATH, json=body).json()
    db = service.store
    account_id = receipt["id"]
    row = db.account(account_id, private=True)
    calls = []
    monkeypatch.setattr("app.browser_runtime.start_managed_browser", lambda *a, **kw: 19300 + account_id)
    monkeypatch.setattr(CDPBrowser, "command", lambda self, name, args: calls.append((name, args)) or {})
    monkeypatch.setattr(CDPBrowser, "evaluate", lambda self, expr, **kw:
                        "https://elevenlabs.io" if expr == "location.origin" else "firebaseLocalStorageDb" in expr)
    monkeypatch.setattr(CDPBrowser, "collect_auth", lambda self: {"access_token": row["access_token"]})
    for _ in range(2):
        with service.browser_runtime.lease(row):
            assert not db.account(account_id, private=True)["pending_profile"]
    assert [name for name, args in calls] == ["Network.setCookies", "Page.navigate"]
    assert len(calls[0][1]["cookies"]) == 1 and calls[0][1]["cookies"][0]["httpOnly"]
    assert db.account(account_id)["status"] == "pending"


def test_wrong_origin_does_not_consume_or_apply_profile(api, monkeypatch):
    client, service = api
    account_id = client.post(PATH, json=profile()).json()["id"]
    row = service.store.account(account_id, private=True)
    monkeypatch.setattr("app.browser_runtime.start_managed_browser", lambda *a, **kw: 19300 + account_id)
    monkeypatch.setattr(CDPBrowser, "evaluate", lambda *a, **kw: "https://external.invalid")
    monkeypatch.setattr(CDPBrowser, "command", lambda *a, **kw: pytest.fail("wrong origin"))
    with pytest.raises(BrowserError, match="origin"):
        service.browser_runtime.acquire(row)
    assert service.store.account(account_id, private=True)["pending_profile"]
