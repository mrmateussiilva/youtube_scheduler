import json
from contextlib import closing
from unittest.mock import MagicMock, Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

import google_api as google
import main
from tests.test_service import PAYLOAD, WHEN

HEADERS = {"Origin": main.ORIGIN}
CHANNEL = "UC" + "a" * 22


@pytest.fixture
def browser(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA", tmp_path / "data")
    monkeypatch.setattr(main, "ENV_FILE", tmp_path / ".env.v2")
    monkeypatch.setattr(google, "ROOT", tmp_path / "credentials")
    monkeypatch.setattr(google, "TOKENS", google.ROOT / "v2")
    monkeypatch.setattr(main, "worker", lambda stop: stop.wait())
    monkeypatch.setenv("API_TOKEN", "bot-secret")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "web.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "never-display")
    monkeypatch.setenv("PUBLIC_URL", main.ORIGIN)
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    identity = {
        "sub": "100",
        "email": "admin@example.com",
        "name": "Admin",
        "picture": "",
    }
    monkeypatch.setattr(google, "finish_login", Mock(return_value=identity))
    path = google.TOKENS / "channels/music.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"channel_id": CHANNEL, "refresh_token": "not-public"}))
    with TestClient(
        main.app,
        base_url="https://127.0.0.1:8082",
        client=("127.0.0.1", 5678),
        headers=HEADERS,
        follow_redirects=False,
    ) as c:
        yield c


def sign_in(browser):
    response = browser.post("/auth/google/login")
    state = parse_qs(urlsplit(response.headers["location"]).query)["state"][0]
    response = browser.get(
        "/auth/google/callback", params={"state": state, "code": "ok"}
    )
    assert response.headers["location"] == "/"
    return browser.get("/admin/state").json()["csrf"]


@pytest.fixture
def admin(browser):
    browser.headers["X-CSRF-Token"] = sign_in(browser)
    return browser


def test_local_and_session(browser):
    assert (
        browser.get(
            "/admin/state", headers={"Authorization": "Bearer bot-secret"}
        ).status_code
        == 401
    )
    assert (
        browser.get("/", headers={"Host": "youtube.corrigeja.com.br"}).status_code
        == 404
    )
    assert browser.get("/static/app.js", headers={"CF-Ray": "x"}).status_code == 404
    assert browser.get("/static/main.py").status_code == 404
    assert (
        "frame-ancestors 'none'" in browser.get("/").headers["content-security-policy"]
    )
    csrf = sign_in(browser)
    assert browser.get("/health").status_code == 401
    assert browser.post("/admin/rotate", json={"confirm": True}).status_code == 403
    assert (
        browser.post(
            "/admin/rotate",
            headers={"Origin": "https://bad.invalid", "X-CSRF-Token": csrf},
            json={"confirm": True},
        ).status_code
        == 403
    )
    assert browser.post("/admin/logout", json={"csrf": csrf}).is_success
    assert browser.get("/admin/state").status_code == 401


def test_config_and_rotation(admin):
    prefs = {
        "channel": "music",
        "privacy": "private",
        "category_id": "27",
        "timezone": "UTC",
    }
    assert (
        admin.post("/admin/settings", json=prefs | {"path": "/etc"}).status_code == 422
    )
    assert (
        admin.post("/admin/settings", json=prefs | {"privacy": "public"}).status_code
        == 422
    )
    assert admin.post("/admin/settings", json=prefs).is_success
    assert admin.post("/admin/rotate", json={}).status_code == 409
    assert admin.post("/admin/rotate", json={"confirm": True}).is_success
    token = main.ENV_FILE.read_text().split("=", 1)[1].strip()
    assert main.ENV_FILE.stat().st_mode & 0o777 == 0o600
    assert (
        admin.get("/health", headers={"Authorization": "Bearer bot-secret"}).status_code
        == 401
    )
    assert (
        admin.get("/health", headers={"Authorization": "Bearer " + token}).status_code
        == 200
    )
    response = admin.get("/admin/state")
    assert response.json()["prefs"] == prefs
    for secret in [token, "not-public", "bot-secret", "never-display"]:
        assert secret not in response.text


def test_panel_shares_queue(admin):
    assert (
        admin.post("/admin/jobs", json=PAYLOAD | {"privacy": "public"}).status_code
        == 409
    )
    assert (
        admin.post("/admin/jobs", json=PAYLOAD | {"publish_at": WHEN}).status_code
        == 409
    )
    job = admin.post("/admin/jobs", json=PAYLOAD).json()["id"]
    assert (
        admin.post(
            "/upload", json=PAYLOAD, headers={"Authorization": "Bearer bot-secret"}
        ).json()["id"]
        == job
    )
    url = f"/admin/jobs/{job}/"
    assert admin.post(url + "cancel", json={}).status_code == 409
    assert admin.post(url + "cancel", json={"confirm": True}).is_success
    assert admin.post(url + "retry", json={"confirm": True}).status_code == 409
    assert [e["message"] for e in admin.get(url + "events").json()] == [
        "queued",
        "cancelled",
    ]


def test_cancel_race(admin, monkeypatch):
    job = admin.post("/admin/jobs", json=PAYLOAD).json()["id"]
    upload = Mock()
    monkeypatch.setattr(google, "youtube", Mock())
    monkeypatch.setattr(google, "upload", upload)

    def cancel(*_):
        assert admin.post(
            f"/admin/jobs/{job}/cancel", json={"confirm": True}
        ).is_success

    monkeypatch.setattr(google, "download", cancel)
    main.process({"id": job})
    upload.assert_not_called()
    assert admin.get("/admin/state").json()["jobs"][0]["state"] == "cancelled"


def test_safe_resume(admin):
    job = admin.post("/admin/jobs", json=PAYLOAD).json()["id"]
    url = f"/admin/jobs/{job}/retry"
    main.update(job, "uncertain", "reconcile_upload")
    assert admin.post(url, json={"confirm": True}).status_code == 409
    main.update(job, "failed", "thumbnail", "video")
    assert admin.post(url, json={"confirm": True}).is_success
    current = admin.get("/admin/state").json()["jobs"][0]
    assert current["video_id"] == "video" and current["state"] == "processing"


def test_publication_reconciliation(admin, monkeypatch):
    job = admin.post("/admin/jobs", json=PAYLOAD).json()["id"]
    main.update(job, "done", video_id="v")
    monkeypatch.setattr(google, "youtube", Mock())
    item = {
        "snippet": {"channelId": CHANNEL, "publishedAt": WHEN},
        "status": {"privacyStatus": "private", "uploadStatus": "processed"},
    }
    observe = Mock(return_value={"v": item})
    monkeypatch.setattr(google, "observations", observe)
    main.reconcile()
    main.reconcile()
    observe.assert_called_once()
    assert admin.get("/admin/state").json()["jobs"][0]["published"] is None
    with closing(main.database()) as db:
        db.execute("UPDATE jobs SET checked=NULL")
    item["status"]["privacyStatus"] = "public"
    main.reconcile()
    assert admin.get("/admin/state").json()["jobs"][0]["published"] == WHEN


def test_integration_state(admin, monkeypatch):
    oauth = admin.post(
        "/admin/oauth", json={"alias": "music", "channel_id": CHANNEL, "confirm": "yes"}
    )
    assert oauth.headers["location"].startswith("https://accounts.google.com/")
    assert "code_challenge=" in oauth.headers["location"]
    callback = google.INTEGRATION_PATH
    assert admin.get(callback + "?state=wrong&code=bad").status_code == 403
    assert (
        admin.post(
            "/admin/oauth", json={"alias": "music", "channel_id": "UC" + "b" * 22}
        ).status_code
        == 422
    )
    finish = Mock(return_value={"refresh_token": "offline"})
    monkeypatch.setattr(google, "finish_oauth", finish)
    response = admin.post("/admin/oauth", json={})
    params = parse_qs(urlsplit(response.headers["location"]).query)
    assert params["redirect_uri"] == [main.ORIGIN + callback]
    assert params["access_type"] == ["offline"]
    assert params["scope"] == [google.DRIVE[0]]
    assert "include_granted_scopes" not in params
    query = {"state": params["state"][0], "code": "ok"}
    assert admin.get(callback, params=query).status_code == 303
    assert admin.get(callback, params=query).status_code == 403
    assert (google.TOKENS / "drive.json").stat().st_mode & 0o777 == 0o600


def test_change_schedule(admin, monkeypatch):
    job = admin.post(
        "/admin/jobs", json=PAYLOAD | {"publish_at": WHEN, "confirm": True}
    ).json()["id"]
    with closing(main.database()) as db:
        db.execute("UPDATE jobs SET state='done',video_id='abc',confirmed=?", (WHEN,))
    client = Mock()
    monkeypatch.setattr(google, "youtube", Mock(return_value=client))
    monkeypatch.setattr(google, "can_edit", lambda _: True)
    new = "2099-05-11T15:00:00+00:00"

    def private(t):
        return {"items": [{"status": {"privacyStatus": "private", "publishAt": t}}]}

    client.videos().list.return_value.execute.side_effect = [
        private(WHEN),
        private(WHEN),
        private(WHEN),
        private(new),
    ]
    path = f"/admin/jobs/{job}/schedule"
    body = {"confirm": True, "publish_at": new}
    assert admin.post(path, json=body).status_code == 409
    assert admin.post(path, json=body).is_success
    assert admin.get("/admin/state").json()["jobs"][0]["confirmed"] == new


def test_session_expiry(admin):
    for session in main.app.state.sessions.values():
        session["expires"] = 0
    assert admin.get("/admin/state").status_code == 401
    assert admin.post("/admin/jobs", json=PAYLOAD).status_code == 401


def test_reauth_rejects_wrong_channel(admin, monkeypatch):
    path = google.TOKENS / "channels/music.json"
    before = path.read_bytes()
    flow = Mock()
    flow.credentials.to_json.return_value = '{"refresh_token":"hidden"}'
    monkeypatch.setattr(
        google,
        "begin_oauth",
        lambda *_: (flow, "https://accounts.google.com/?state=state1", "state1"),
    )
    client = Mock()
    client.channels().list.return_value.execute.return_value = {
        "items": [{"id": "UC-other"}]
    }
    monkeypatch.setattr(google, "build", Mock(return_value=client))
    response = admin.post(
        "/admin/oauth", json={"alias": "music", "channel_id": CHANNEL, "confirm": "yes"}
    )
    state = parse_qs(urlsplit(response.headers["location"]).query)["state"][0]
    result = admin.get(google.INTEGRATION_PATH, params={"code": "code", "state": state})
    assert "oauth=failed" in result.headers["location"]
    assert path.read_bytes() == before


def test_progress_and_event_safety(admin, monkeypatch):
    job = admin.post("/admin/jobs", json=PAYLOAD).json()["id"]
    main.update(job, "downloading")
    monkeypatch.setitem(main.progress, job, 47)
    assert admin.get("/admin/state").json()["jobs"][0]["progress"] == 47
    monkeypatch.setattr(
        google, "auth_status", Mock(side_effect=RuntimeError("private-error"))
    )
    assert not admin.post("/admin/integration", json={"alias": "music"}).json()["ok"]
    assert "private-error" not in admin.get("/admin/state").text


def test_docker_rotation_persists(admin, monkeypatch):
    monkeypatch.setattr(main, "DOCKER", True)
    monkeypatch.setattr(main, "ENV_FILE", main.DATA / "api-token.env")
    assert main.integration_token() == "bot-secret"
    assert admin.post("/admin/rotate", json={"confirm": True}).is_success
    assert main.integration_token() == main.app.state.token != "bot-secret"
    assert main.ENV_FILE.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("alias", [None, "principal"])
def test_web_code_exchange(browser, monkeypatch, alias):
    import requests

    redirect = main.ORIGIN + google.INTEGRATION_PATH
    flow, url, state = google.begin_oauth(alias, False, redirect)
    params = parse_qs(urlsplit(url).query)
    assert params["state"] == [state]
    assert params["redirect_uri"] == [redirect]
    assert params["code_challenge_method"] == ["S256"]

    def exchange(self, request, **kwargs):
        assert request.url == "https://oauth2.googleapis.com/token"
        body = parse_qs(request.body)
        assert body["code_verifier"] == [flow.code_verifier]
        assert body["redirect_uri"] == [redirect]
        response = requests.Response()
        response.request = request
        response.url = request.url
        response.status_code = 200
        response._content = json.dumps(
            {
                "access_token": "fake-access",
                "refresh_token": "fake-refresh",
                "token_type": "Bearer",
                "expires_in": 3600,
                "scope": params["scope"][0],
            }
        ).encode()
        return response

    monkeypatch.setattr(requests.Session, "send", exchange)
    client = Mock()
    client.channels.return_value.list.return_value.execute.return_value = {
        "items": [{"id": CHANNEL}]
    }
    monkeypatch.setattr(google, "build", Mock(return_value=client))
    monkeypatch.setattr(google, "AuthorizedSession", MagicMock())
    info = google.finish_oauth(flow, "test-code", alias, CHANNEL)
    assert info["refresh_token"] == "fake-refresh"
    if alias:
        assert info["channel_id"] == CHANNEL
