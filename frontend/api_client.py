"""Client HTTP du portail vers l'API.

- Les jetons sont gardés uniquement dans la mémoire du serveur Streamlit : jamais dans
  le navigateur, jamais sur disque. Le navigateur ne reçoit qu'un identifiant de session
  aléatoire (cookie apisec_sid, SameSite=Strict) qui permet de retrouver la session après
  un rechargement de page (F5). Cet identifiant est lié au navigateur (User-Agent) et
  effacé à la déconnexion.
- Renouvellement automatique du jeton d'accès expiré (refresh token, une fois).
- Session révoquée ou compte suspendu → déconnexion locale immédiate.
- Aucun jeton ni clé n'est jamais affiché ou journalisé.
"""
import hashlib
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000/api/v1").rstrip("/")
API_ROOT = API_BASE_URL.rsplit("/api/", 1)[0]
TIMEOUT = 30.0

_SESSION_ENDED = {"TOKEN_REVOKED", "INVALID_TOKEN", "TOKEN_EXPIRED", "ACCOUNT_DISABLED"}
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
logger = logging.getLogger("portal")


@st.cache_resource
def _portal_secret() -> str | None:
    """Secret partagé avec l'API (PORTAL_PROXY_SECRET) : variable d'environnement, sinon .env."""
    value = os.getenv("PORTAL_PROXY_SECRET")
    if value is None and ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith("PORTAL_PROXY_SECRET="):
                value = line.split("=", 1)[1].strip()
    return (value or "").strip() or None  # tolère les fins de ligne Windows (\r)


def browser_ip() -> str | None:
    """Adresse du navigateur, lue sur la connexion WebSocket (jamais un en-tête du client)."""
    try:
        from streamlit.runtime import get_instance
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        ctx = get_script_run_ctx()
        info = get_instance()._session_mgr.get_session_info(ctx.session_id) if ctx else None
        if not (info and info.client):
            return None
        req = info.client.request
        if os.getenv("PORTAL_TRUST_PROXY") == "1":
            # Derrière Caddy / Nginx (HTTPS) : la connexion vient du proxy, qui AJOUTE l'IP du
            # client en dernier dans X-Forwarded-For. On prend la dernière valeur, la seule
            # écrite par le proxy (les précédentes peuvent venir du client).
            forwarded = req.headers.get("X-Forwarded-For", "")
            if forwarded:
                return forwarded.split(",")[-1].strip()
        return req.remote_ip
    except Exception:  # API interne de Streamlit : on retombe sur l'IP du portail
        return None


def _forward_headers() -> dict:
    secret, ip = _portal_secret(), browser_ip()
    return {"X-Portal-Secret": secret, "X-Forwarded-For": ip} if secret and ip else {}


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


# ---------------- Session conservée après F5 ----------------
COOKIE = "apisec_sid"
SESSION_TTL_S = 7 * 24 * 3600  # durée du refresh token


@st.cache_resource
def _store() -> tuple[dict, threading.Lock]:
    """sid -> {"auth": dict de session, "ua": empreinte du navigateur, "expires": ts}."""
    return {}, threading.Lock()


def _ua_hash() -> str:
    try:
        ua = st.context.headers.get("User-Agent", "")
    except Exception:
        ua = ""
    return hashlib.sha256(ua.encode()).hexdigest()


def _remember_session() -> None:
    """Après une connexion : identifiant aléatoire côté navigateur, jetons côté serveur."""
    sessions, lock = _store()
    sid = secrets.token_urlsafe(32)
    with lock:
        sessions[sid] = {"auth": st.session_state["auth"], "ua": _ua_hash(),
                         "expires": time.time() + SESSION_TTL_S}
    st.session_state["sid"] = sid
    st.session_state["cookie_op"] = ("set", sid)  # écrit au prochain affichage (app.py)


def restore_session() -> bool:
    """Nouvelle session Streamlit (F5, nouvel onglet) : reprend la session du cookie."""
    if is_logged_in():
        return True
    try:
        sid = st.context.cookies.get(COOKIE)
    except Exception:
        sid = None
    if not sid:
        return False
    sessions, lock = _store()
    now = time.time()
    with lock:
        for k in [k for k, v in sessions.items() if v["expires"] < now]:
            del sessions[k]  # nettoyage des sessions expirées
        entry = sessions.get(sid)
        if entry is None or not secrets.compare_digest(entry["ua"], _ua_hash()):
            entry = None
    if entry is None:
        st.session_state["cookie_op"] = ("clear", None)  # cookie inconnu ou d'un autre navigateur
        return False
    st.session_state["auth"] = entry["auth"]  # même objet : les rotations de jetons sont partagées
    st.session_state["sid"] = sid
    me = get("/auth/me")  # renouvelle un JWT expiré ; session révoquée → end_session
    if me.ok:
        entry["auth"]["user"] = me.data
    return me.ok


def cookie_script() -> str | None:
    """JavaScript à exécuter dans la page pour écrire ou effacer le cookie (une fois)."""
    op = st.session_state.pop("cookie_op", None)
    if op is None:
        return None
    action, sid = op
    secure = "(location.protocol === 'https:' ? '; Secure' : '')"
    if action == "set":
        value = f"'{COOKIE}={sid}; Path=/; Max-Age={SESSION_TTL_S}; SameSite=Strict' + {secure}"
    else:
        value = f"'{COOKIE}=; Path=/; Max-Age=0; SameSite=Strict' + {secure}"
    return f"<script>try {{ window.parent.document.cookie = {value}; }} catch (e) {{}}</script>"


def end_session(flash: str | None = None) -> None:
    """Oublie la session ici ET côté serveur du portail, et efface le cookie."""
    sid = st.session_state.get("sid")
    if sid:
        sessions, lock = _store()
        with lock:
            sessions.pop(sid, None)
    clear_session()
    st.session_state["cookie_op"] = ("clear", None)
    if flash:
        st.session_state["flash"] = flash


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
    h = {**_forward_headers(), **(headers or {})}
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
        end_session("Votre session a expiré, reconnectez-vous." if res.error_code == "TOKEN_EXPIRED"
                    else "Votre session a été révoquée ou votre compte suspendu.")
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
        _remember_session()
    return res


def register(full_name: str, email: str, password: str, role: str) -> ApiResult:
    return post("/auth/register", auth=False,
                json={"full_name": full_name, "email": email, "password": password, "role": role})


def logout() -> None:
    if is_logged_in():
        get("/auth/me")  # renouvelle d'abord un JWT expiré : on révoque le DERNIER refresh token
    token = st.session_state.get("auth", {}).get("refresh_token")
    if token:
        post("/auth/logout", json={"refresh_token": token})
    end_session()


def call_sentiment(api_key: str, text: str) -> ApiResult:
    """Appel du service IA avec la clé API (et non le JWT), comme le ferait une application."""
    return post("/ai/sentiment", auth=False, json={"text": text}, headers={"X-API-Key": api_key})
