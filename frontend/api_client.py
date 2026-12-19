"""Client HTTP du portail vers l'API.

- Les jetons sont gardés uniquement dans st.session_state (mémoire du serveur
  Streamlit, propre à chaque session) : jamais dans le navigateur, jamais sur disque.
- Renouvellement automatique du jeton d'accès expiré (refresh token, une fois).
- Session révoquée ou compte suspendu → déconnexion locale immédiate.
- Aucun jeton ni clé n'est jamais affiché ou journalisé.
"""
import os
from dataclasses import dataclass, field
from typing import Any

import httpx
import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000/api/v1").rstrip("/")
API_ROOT = API_BASE_URL.rsplit("/api/", 1)[0]
TIMEOUT = 30.0

_SESSION_ENDED = {"TOKEN_REVOKED", "INVALID_TOKEN", "TOKEN_EXPIRED", "ACCOUNT_DISABLED"}


@dataclass
class ApiResult:
    ok: bool
    status: int
    data: Any = None
    message: str = ""
    error_code: str | None = None
    details: list = field(default_factory=list)
    headers: dict = field(default_factory=dict)


@st.cache_resource
def _http() -> httpx.Client:
    # Client partagé (pool de connexions) ; les en-têtes d'auth sont passés par requête
    return httpx.Client(base_url=API_BASE_URL, timeout=TIMEOUT)


def _parse(resp: httpx.Response) -> ApiResult:
    try:
        body = resp.json() if resp.content else {}
    except ValueError:
        body = {}
    headers = {k.lower(): v for k, v in resp.headers.items()}
    if resp.status_code < 400:
        return ApiResult(True, resp.status_code, body.get("data"), body.get("message", ""),
                         headers=headers)
    err = body.get("error", {}) if isinstance(body, dict) else {}
    return ApiResult(
        False, resp.status_code, None,
        err.get("message", f"Erreur HTTP {resp.status_code}"),
        err.get("code"), err.get("details", []), headers,
    )


# ---------------- Session ----------------

def is_logged_in() -> bool:
    return bool(st.session_state.get("auth", {}).get("access_token"))


def current_user() -> dict:
    return st.session_state.get("auth", {}).get("user", {})


def has_perm(permission: str) -> bool:
    return permission in current_user().get("permissions", [])


def _store_tokens(data: dict, user: dict | None = None) -> None:
    auth = st.session_state.setdefault("auth", {})
    auth["access_token"] = data["access_token"]
    auth["refresh_token"] = data["refresh_token"]
    if user is not None:
        auth["user"] = user


def clear_session() -> None:
    for k in list(st.session_state.keys()):
        del st.session_state[k]


# ---------------- Requêtes ----------------

def request(method: str, path: str, *, auth: bool = True, json: Any = None,
            params: dict | None = None, headers: dict | None = None,
            _retry: bool = True) -> ApiResult:
    h = dict(headers or {})
    if auth and is_logged_in():
        h["Authorization"] = f"Bearer {st.session_state['auth']['access_token']}"
    if params:
        params = {k: v for k, v in params.items() if v is not None}
    try:
        resp = _http().request(method, path, json=json, params=params, headers=h)
    except httpx.HTTPError:
        return ApiResult(False, 0, message="API injoignable : vérifiez que le backend est démarré.",
                         error_code="API_UNREACHABLE")
    res = _parse(resp)

    if auth and res.status == 401 and res.error_code == "TOKEN_EXPIRED" and _retry and _refresh():
        return request(method, path, auth=auth, json=json, params=params, headers=headers,
                       _retry=False)
    if auth and res.status in (401, 403) and res.error_code in _SESSION_ENDED and is_logged_in():
        clear_session()
        st.session_state["flash"] = "Votre session a été révoquée ou votre compte suspendu."
        st.rerun()
    return res


def _refresh() -> bool:
    token = st.session_state.get("auth", {}).get("refresh_token")
    if not token:
        return False
    res = request("POST", "/auth/refresh", auth=False, json={"refresh_token": token})
    if res.ok:
        _store_tokens(res.data)
    return res.ok


def get(path, **kw) -> ApiResult:
    return request("GET", path, **kw)


def post(path, **kw) -> ApiResult:
    return request("POST", path, **kw)


def put(path, **kw) -> ApiResult:
    return request("PUT", path, **kw)


def patch(path, **kw) -> ApiResult:
    return request("PATCH", path, **kw)


def delete(path, **kw) -> ApiResult:
    return request("DELETE", path, **kw)


# ---------------- Authentification ----------------

def login(email: str, password: str) -> ApiResult:
    res = post("/auth/login", auth=False, json={"email": email, "password": password})
    if res.ok:
        _store_tokens(res.data, res.data["user"])
    return res


def register(full_name: str, email: str, password: str, role: str) -> ApiResult:
    return post("/auth/register", auth=False,
                json={"full_name": full_name, "email": email, "password": password, "role": role})


def logout() -> None:
    token = st.session_state.get("auth", {}).get("refresh_token")
    if token:
        post("/auth/logout", json={"refresh_token": token})
    clear_session()


def call_sentiment(api_key: str, text: str) -> ApiResult:
    """Appel du service IA avec la clé API (et non le JWT), comme le ferait une application."""
    return post("/ai/sentiment", auth=False, json={"text": text}, headers={"X-API-Key": api_key})
