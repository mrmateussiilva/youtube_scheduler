"""Login administrativo com ID Tokens assinados de verdade; só a rede é simulada."""

import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from google.auth import crypt, jwt

import google_api as google
import main

ORIGIN = "https://painel.example.com"
CLIENT_ID = "web.apps.googleusercontent.com"
ADMIN = "admin@example.com"
PROXY = {"Host": "painel.example.com", "X-Forwarded-Proto": "https", "Origin": ORIGIN}


def keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return crypt.RSASigner.from_string(private, "test"), public


SIGNER, PUBLIC_KEY = keypair()
OTHER_SIGNER, _ = keypair()


def environment(monkeypatch, tmp_path, **changes):
    monkeypatch.setattr(main, "DATA", tmp_path / "data")
    monkeypatch.setattr(google, "TOKENS", tmp_path / "credentials")
    monkeypatch.setattr(main, "worker", lambda stop: stop.wait())
    values = {
        "API_TOKEN": "bot-secret",
        "GOOGLE_CLIENT_ID": CLIENT_ID,
        "GOOGLE_CLIENT_SECRET": "client-secret",
        "PUBLIC_URL": ORIGIN + "/",
        "ADMIN_EMAILS": " Admin@Example.com , second@example.com",
    } | changes
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(google.id_token, "_fetch_certs", lambda *_: {"test": PUBLIC_KEY})


def client():
    return TestClient(
        main.app, base_url=ORIGIN, headers=PROXY, follow_redirects=False
    )


@pytest.fixture
def browser(tmp_path, monkeypatch):
    environment(monkeypatch, tmp_path)
    with client() as c:
        yield c


def start(browser):
    response = browser.post("/auth/google/login")
    assert response.status_code == 303
    query = parse_qs(urlsplit(response.headers["location"]).query)
    return response, {k: v[0] for k, v in query.items()}


def login(browser, monkeypatch, claims=None, signer=SIGNER):
    """Executa o fluxo inteiro; o endpoint de token devolve o ID Token montado aqui."""
    _, params = start(browser)
    now = int(time.time())
    payload = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "azp": CLIENT_ID,
        "sub": "100",
        "email": ADMIN,
        "email_verified": True,
        "name": "Admin <Teste>",
        "picture": "https://lh3.googleusercontent.com/a/x",
        "nonce": params["nonce"],
        "iat": now,
        "exp": now + 600,
    } | (claims or {})

    def exchange(self, request, **kwargs):
        assert request.url == "https://oauth2.googleapis.com/token"
        body = parse_qs(request.body)
        # PKCE: o verificador enviado corresponde ao desafio da autorização.
        digest = hashlib.sha256(body["code_verifier"][0].encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        assert challenge == params["code_challenge"]
        assert body["redirect_uri"] == [ORIGIN + google.LOGIN_PATH]
        response = requests.Response()
        response.request, response.url, response.status_code = request, request.url, 200
        response._content = json.dumps(
            {
                "access_token": "access-secret",
                "token_type": "Bearer",
                "expires_in": 3600,
                "scope": params["scope"],
                "id_token": jwt.encode(signer, payload).decode(),
            }
        ).encode()
        return response

    monkeypatch.setattr(requests.Session, "send", exchange)
    return browser.get(
        google.LOGIN_PATH, params={"state": params["state"], "code": "code"}
    )


def refused(browser, response, reason):
    assert response.headers["location"] == "/?login=" + reason
    assert "scheduler" not in browser.cookies
    assert browser.get("/admin/state").status_code == 401


def test_authorization_request(browser):
    response, params = start(browser)
    assert params["redirect_uri"] == ORIGIN + "/auth/google/callback"
    assert params["scope"].split() == google.IDENTITY
    assert params["prompt"] == "select_account"
    assert params["code_challenge_method"] == "S256"
    assert params["state"] and params["nonce"]
    assert params["access_type"] == "online"
    cookie = response.headers["set-cookie"].lower()
    assert all(x in cookie for x in ("httponly", "secure", "samesite=lax"))


def test_login_session_and_logout(browser, monkeypatch):
    response = login(browser, monkeypatch)
    assert response.headers["location"] == "/"
    cookie = next(
        c for c in response.headers.get_list("set-cookie") if c.startswith("scheduler=")
    ).lower()
    assert all(x in cookie for x in ("httponly", "secure", "samesite=lax"))
    assert 'id="shell"' in browser.get("/").text
    panel = browser.get("/admin/state")
    state = panel.json()
    assert state["user"] == {
        "name": "Admin <Teste>",
        "email": ADMIN,
        "picture": "https://lh3.googleusercontent.com/a/x",
    }
    for secret in ("access-secret", "client-secret", "bot-secret"):
        assert secret not in panel.text
    assert browser.post("/admin/logout", json={}).status_code == 403
    assert browser.post("/admin/logout", json={"csrf": "wrong"}).status_code == 403
    evil = {"Origin": "https://evil.example", "X-CSRF-Token": state["csrf"]}
    assert browser.post("/admin/logout", headers=evil, json={}).status_code == 403
    sid = browser.cookies["scheduler"]
    assert browser.post("/admin/logout", json={"csrf": state["csrf"]}).is_success
    # O identificador antigo não volta a valer.
    browser.cookies.set("scheduler", sid)
    assert browser.get("/admin/state").status_code == 401


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "other.apps.googleusercontent.com"},
        {"azp": "other.apps.googleusercontent.com"},
        {"iss": "https://evil.example"},
        {"exp": 1, "iat": 0},
        {"nonce": "replayed"},
        {"email_verified": False},
        {"email_verified": "true"},
        {"sub": ""},
        {"email": None},
    ],
)
def test_invalid_id_token(browser, monkeypatch, claims):
    refused(browser, login(browser, monkeypatch, claims), "failed")


def test_invalid_signature(browser, monkeypatch):
    refused(browser, login(browser, monkeypatch, signer=OTHER_SIGNER), "failed")


def test_unauthorized_account(browser, monkeypatch):
    response = login(browser, monkeypatch, {"email": "intruder@example.com"})
    refused(browser, response, "unauthorized")
    assert "não tem acesso" in browser.get(response.headers["location"]).text


def test_identity_bound_to_sub(browser, monkeypatch):
    assert login(browser, monkeypatch).headers["location"] == "/"
    browser.cookies.clear()
    # Mesmo e-mail em outra conta Google, por exemplo um endereço recriado.
    refused(browser, login(browser, monkeypatch, {"sub": "999"}), "unauthorized")
    assert login(browser, monkeypatch).headers["location"] == "/"


def test_state_cancel_and_replay(browser):
    _, params = start(browser)
    forged = {"state": "forged", "code": "x"}
    refused(browser, browser.get(google.LOGIN_PATH, params=forged), "expired")
    _, params = start(browser)
    query = {"state": params["state"], "error": "access_denied"}
    refused(browser, browser.get(google.LOGIN_PATH, params=query), "denied")
    refused(browser, browser.get(google.LOGIN_PATH, params=query), "expired")


def test_callback_requires_same_browser(browser):
    _, params = start(browser)
    browser.cookies.clear()
    query = {"state": params["state"], "code": "x"}
    refused(browser, browser.get(google.LOGIN_PATH, params=query), "expired")


def test_expired_attempt_and_limit(browser):
    _, params = start(browser)
    next(iter(main.app.state.logins.values()))["expires"] = 0
    query = {"state": params["state"], "code": "x"}
    refused(browser, browser.get(google.LOGIN_PATH, params=query), "expired")
    for _ in range(505):
        browser.cookies.clear()
        start(browser)
    assert len(main.app.state.logins) == 500


def test_session_revocation(browser, monkeypatch):
    login(browser, monkeypatch)
    main.app.state.auth["emails"] = frozenset()
    assert browser.get("/admin/state").status_code == 401


def test_cross_origin_and_proxy(browser):
    assert (
        browser.post(
            "/auth/google/login", headers={"Origin": "https://evil.example"}
        ).status_code
        == 403
    )
    assert browser.get("/", headers={"Host": "other.example"}).status_code == 404
    assert browser.get("/", headers={"X-Forwarded-Proto": "http"}).status_code == 404
    assert browser.get("/static/app.js").status_code == 401
    assert browser.post("/admin/login", data={"key": "x"}).status_code in (404, 405)


def test_bearer_independent_of_sessions(browser, monkeypatch):
    login(browser, monkeypatch)
    assert browser.get("/health").status_code == 401
    assert browser.get("/channels").status_code == 401
    browser.cookies.clear()
    bearer = {"Authorization": "Bearer bot-secret"}
    assert browser.get("/health", headers=bearer).status_code == 200
    assert browser.get("/admin/state", headers=bearer).status_code == 401


@pytest.mark.parametrize(
    "changes",
    [
        {"GOOGLE_CLIENT_ID": ""},
        {"GOOGLE_CLIENT_SECRET": ""},
        {"PUBLIC_URL": ""},
        {"ADMIN_EMAILS": " , "},
    ],
)
def test_missing_configuration_keeps_api(tmp_path, monkeypatch, changes):
    environment(monkeypatch, tmp_path, **changes)
    origin = main.public_origin(changes.get("PUBLIC_URL", ORIGIN)) or main.ORIGIN
    with TestClient(
        main.app, base_url=origin, client=("127.0.0.1", 1), follow_redirects=False
    ) as c:
        headers = {"Origin": origin}
        if origin == ORIGIN:
            headers |= PROXY
        response = c.post("/auth/google/login", headers=headers)
        assert response.headers["location"] == "/?login=config"
        bearer = {"Authorization": "Bearer bot-secret"}
        assert c.get("/health", headers=bearer).status_code == 200


@pytest.mark.parametrize(
    "value,expected",
    [
        ("https://Painel.Example.com:443/", "https://painel.example.com"),
        ("http://127.0.0.1:8082", "http://127.0.0.1:8082"),
        ("http://painel.example.com", None),
        ("https://painel.example.com/painel", None),
        ("https://user@painel.example.com", None),
        ("https://painel.example.com:abc", None),
        ("painel.example.com", None),
    ],
)
def test_public_url(value, expected):
    assert main.public_origin(value) == expected
