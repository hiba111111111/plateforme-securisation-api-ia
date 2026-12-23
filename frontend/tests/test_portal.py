"""Tests du portail Streamlit (AppTest) contre un backend RÉEL en cours d'exécution.

Prérequis : backend lancé (API_BASE_URL, défaut http://127.0.0.1:8000/api/v1) et
variables ADMIN_EMAIL / ADMIN_PASSWORD du compte admin initial.
    cd frontend && pytest tests -q
Les tests sont ignorés si l'API ne répond pas.
"""
import os
import sys
import uuid
from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest

FRONTEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FRONTEND))

API = os.getenv("API_BASE_URL", "http://127.0.0.1:8000/api/v1")
PWD = "Str0ngPassw0rd"

try:
    httpx.get(f"{API}/health", timeout=3).raise_for_status()
except Exception:  # pragma: no cover
    pytest.skip("Backend non démarré", allow_module_level=True)


def _login(email, password=PWD) -> dict:
    data = httpx.post(f"{API}/auth/login", json={"email": email, "password": password}).json()
    return data["data"]


def _user(role="consumer") -> dict:
    email = f"{role}-{uuid.uuid4().hex[:8]}@demo.io"
    httpx.post(f"{API}/auth/register",
               json={"email": email, "full_name": f"Test {role}", "password": PWD, "role": role})
    return _login(email)


def _admin() -> dict:
    return _login(os.environ["ADMIN_EMAIL"], os.environ["ADMIN_PASSWORD"])


def _page(view: str, session: dict | None = None) -> AppTest:
    at = AppTest.from_file(str(FRONTEND / view), default_timeout=30)
    if session:
        at.session_state["auth"] = {"access_token": session["access_token"],
                                    "refresh_token": session["refresh_token"],
                                    "user": session["user"]}
    return at.run()


def _search(at: AppTest, user: dict) -> None:
    """Filtre la page Utilisateurs sur l'e-mail du compte puis le sélectionne."""
    next(t for t in at.text_input if t.label == "Rechercher").input(user["email"]).run()
    next(sb for sb in at.selectbox if sb.label == "Utilisateur").set_value(user["id"]).run()


def _text(at: AppTest) -> str:
    parts = [e.value for e in at.markdown] + [e.value for e in at.caption]
    parts += [e.value for e in at.error] + [e.value for e in at.warning]
    parts += [e.value for e in at.success] + [e.value for e in at.info]
    parts += [str(m.label) + " " + str(m.value) for m in at.metric]
    return "\n".join(str(p) for p in parts)


def _auth_headers(session):
    return {"Authorization": f"Bearer {session['access_token']}"}


# ---------------- Menu selon le rôle (logique pure) ----------------
# Note : AppTest (Streamlit 1.41) n'exécute pas st.navigation ; le menu est donc
# testé via navigation.visible_pages, et chaque page est testée directement.

def _menu(session) -> dict[str, list[str]]:
    from navigation import visible_pages

    return {s: [p.view for p in pages]
            for s, pages in visible_pages(session["user"]["permissions"]).items()}


def test_menu_consumer():
    assert _menu(_user("consumer")) == {
        "Mon espace": ["dashboard.py", "applications.py", "playground.py", "account.py"]}


def test_menu_developer():
    m = _menu(_user("developer"))
    assert m["Développeur"] == ["history.py", "docs.py"] and "Administration" not in m


def test_menu_admin():
    m = _menu(_admin())
    assert m["Administration"] == ["admin_overview.py", "admin_users.py", "admin_apps.py",
                                   "admin_audit.py"]
    assert "Développeur" in m


# ---------------- Connexion ----------------

def test_login_page_renders():
    at = AppTest.from_file(str(FRONTEND / "views/login.py"), default_timeout=30).run()
    assert not at.exception
    assert any(b.label == "Se connecter" for b in at.button)
    assert "en ligne" in _text(at)


def test_login_form_success():
    s = _user()
    at = AppTest.from_file(str(FRONTEND / "views/login.py"), default_timeout=30).run()
    at.text_input[0].input(s["user"]["email"])
    at.text_input[1].input(PWD)
    at.button[0].click().run()
    assert not at.exception
    auth = at.session_state["auth"]
    assert auth["user"]["email"] == s["user"]["email"] and auth["access_token"]


def test_register_form_developer():
    email = f"new-{uuid.uuid4().hex[:8]}@demo.io"
    at = AppTest.from_file(str(FRONTEND / "views/login.py"), default_timeout=30).run()
    inputs = at.text_input
    inputs[2].input("Nouveau Dev")
    inputs[3].input(email)
    at.radio[0].set_value("developer")
    inputs[4].input(PWD)
    inputs[5].input(PWD)
    next(b for b in at.button if b.label == "Créer mon compte").click().run()
    assert "Compte créé" in _text(at)
    assert _login(email)["user"]["role"] == "developer"


def test_login_form_wrong_password_shows_error():
    s = _user()
    at = AppTest.from_file(str(FRONTEND / "views/login.py"), default_timeout=30).run()
    at.text_input[0].input(s["user"]["email"])
    at.text_input[1].input("WrongPassw0rd")
    at.button[0].click().run()
    assert "INVALID_CREDENTIALS" in _text(at)


@pytest.mark.parametrize("role", ["consumer", "developer"])
def test_common_pages_render(role):
    s = _user(role)
    for view in ("views/dashboard.py", "views/applications.py", "views/playground.py",
                 "views/account.py"):
        at = _page(view, s)
        assert not at.exception, (view, at.exception)


def test_consumer_sees_summary_only_and_no_dev_pages():
    s = _user("consumer")
    at = _page("views/dashboard.py", s)
    assert "réservées au rôle **Développeur**" in _text(at)
    for view in ("views/history.py", "views/docs.py", "views/admin_users.py"):
        at = _page(view, s)
        assert "pas accès" in _text(at), view


def test_developer_pages():
    s = _user("developer")
    assert "Latence p95" in _text(_page("views/dashboard.py", s))
    for view in ("views/history.py", "views/docs.py"):
        at = _page(view, s)
        assert not at.exception and "pas accès" not in _text(at), view
    assert "pas accès" in _text(_page("views/admin_users.py", s))


def test_admin_pages_render():
    s = _admin()
    for view in ("views/admin_overview.py", "views/admin_users.py", "views/admin_apps.py",
                 "views/admin_audit.py", "views/history.py", "views/docs.py", "views/dashboard.py"):
        at = _page(view, s)
        assert not at.exception, (view, at.exception)
        assert "pas accès" not in _text(at), view


# ---------------- Parcours principal ----------------

def test_create_app_then_key_shown_once_then_revoke():
    s = _user()
    at = _page("views/applications.py", s)
    # Créer une application
    at.text_input[0].input("Portail Test")
    at.button[0].click().run()
    assert not at.exception
    assert "Portail Test" in _text(at)

    # Générer une clé
    name_input = next(t for t in at.text_input if t.label == "Nom de la clé")
    name_input.input("prod")
    next(b for b in at.button if b.label == "Générer").click().run()
    raw = [c.value for c in at.code if c.value.startswith("sk_")]
    assert len(raw) == 1, "la clé doit être affichée"
    assert "plus jamais affichée" in _text(at)

    # Interaction suivante : la clé a disparu de la page ET de la session
    next(b for b in at.button if b.label == "J'ai copié la clé").click().run()
    assert not [c for c in at.code if c.value.startswith("sk_")]
    assert "new_key" not in at.session_state

    # Elle fonctionne contre l'API
    r = httpx.post(f"{API}/ai/sentiment", json={"text": "super"}, headers={"X-API-Key": raw[0]})
    assert r.status_code in (200, 503)

    # Révocation depuis le portail
    key_id = httpx.get(f"{API}/keys", headers=_auth_headers(s)).json()["data"][0]["id"]
    next(sb for sb in at.selectbox if sb.label == "Clé").set_value(key_id)
    next(c for c in at.checkbox if c.label.startswith("Je confirme")).check()
    next(b for b in at.button if b.label == "Révoquer").click().run()
    assert not at.exception
    r = httpx.post(f"{API}/ai/sentiment", json={"text": "super"}, headers={"X-API-Key": raw[0]})
    assert r.status_code == 401 and r.json()["error"]["code"] == "API_KEY_REVOKED"


def test_playground_with_key():
    s = _user()
    h = _auth_headers(s)
    app_id = httpx.post(f"{API}/apps", json={"name": "Playground"}, headers=h).json()["data"]["id"]
    raw = httpx.post(f"{API}/keys", json={"application_id": app_id, "name": "k"},
                     headers=h).json()["data"]["api_key"]

    at = _page("views/playground.py", s)
    at.text_input[0].input(raw)
    at.text_area[0].input("Ce service est excellent, je recommande !")
    next(b for b in at.button if b.label == "Analyser").click().run()
    assert not at.exception
    text = _text(at)
    if "503" in text or "AI_SERVICE_UNAVAILABLE" in text:
        pytest.skip("Modèle IA non chargé côté backend")
    assert "Sentiment" in text and "Quota restant" in text and "Passerelle" in text


def test_playground_invalid_key_shows_gateway_error():
    s = _user()
    at = _page("views/playground.py", s)
    at.text_input[0].input("sk_00000000_" + "a" * 43)
    at.text_area[0].input("test")
    next(b for b in at.button if b.label == "Analyser").click().run()
    assert "INVALID_API_KEY" in _text(at)


def test_admin_suspends_user_from_portal_and_user_session_ends():
    victim = _user()
    at = _page("views/admin_users.py", _admin())
    _search(at, victim["user"])
    next(c for c in at.checkbox if c.label == "Je confirme la suspension").check()
    next(b for b in at.button if b.label == "Suspendre").click().run()
    assert not at.exception

    # Côté victime : sa page suivante la déconnecte
    vat = _page("views/dashboard.py", victim)
    assert "auth" not in vat.session_state


# ---------------- Mot de passe, audit, suppression (points 28, 31, 34) ----------------

def test_change_password_from_portal_ends_session():
    s = _user()
    at = _page("views/account.py", s)
    at.text_input[0].input(PWD)
    at.text_input[1].input("N0uveauPassw0rd")
    at.text_input[2].input("N0uveauPassw0rd")
    next(b for b in at.button if b.label == "Changer le mot de passe").click().run()
    assert not at.exception
    assert "auth" not in at.session_state  # déconnecté
    assert httpx.post(f"{API}/auth/login", json={"email": s["user"]["email"],
                                                 "password": "N0uveauPassw0rd"}).status_code == 200


def test_change_password_mismatch_is_caught_in_portal():
    s = _user()
    at = _page("views/account.py", s)
    at.text_input[0].input(PWD)
    at.text_input[1].input("N0uveauPassw0rd")
    at.text_input[2].input("Different0Pass")
    next(b for b in at.button if b.label == "Changer le mot de passe").click().run()
    assert "ne correspondent pas" in _text(at) and "auth" in at.session_state


def test_admin_resets_password_and_sees_it_in_audit():
    victim = _user()
    at = _page("views/admin_users.py", _admin())
    _search(at, victim["user"])
    next(c for c in at.checkbox if c.label == "Je confirme la réinitialisation").check()
    next(b for b in at.button if b.label == "Réinitialiser").click().run()
    assert not at.exception
    temporary = at.code[0].value  # affiché une seule fois
    assert httpx.post(f"{API}/auth/login", json={"email": victim["user"]["email"],
                                                 "password": temporary}).status_code == 200
    audit = _page("views/admin_audit.py", _admin())
    table = audit.dataframe[0].value
    assert any(victim["user"]["email"] in c for c in table["Cible"])
    assert "Réinitialisation du mot de passe" in set(table["Action"])


def test_owner_deletes_app_from_portal():
    s = _user()
    name = "Suppr " + uuid.uuid4().hex[:6]
    app = httpx.post(f"{API}/apps", json={"name": name}, headers=_auth_headers(s)).json()["data"]
    at = _page("views/applications.py", s)
    next(t for t in at.text_input if t.key == f"del_{app['id']}").input(name)
    next(b for b in at.button if b.label == "Supprimer définitivement").click().run()
    assert not at.exception
    r = httpx.get(f"{API}/apps/{app['id']}", headers=_auth_headers(s))
    assert r.status_code == 404


# ---------------- CRUD des comptes par l'administrateur ----------------

def test_admin_creates_user_and_temp_password_works():
    email = f"cree-{uuid.uuid4().hex[:8]}@demo.io"
    at = _page("views/admin_users.py", _admin())
    next(t for t in at.text_input if t.label == "Nom complet").input("Nouvel Utilisateur")
    next(t for t in at.text_input if t.label == "E-mail").input(email)
    next(b for b in at.button if b.label == "Créer le compte").click().run()
    assert not at.exception
    temporary = at.code[0].value  # affiché une seule fois
    assert httpx.post(f"{API}/auth/login", json={"email": email,
                                                 "password": temporary}).status_code == 200


def test_admin_renames_user_from_portal():
    victim = _user()
    at = _page("views/admin_users.py", _admin())
    _search(at, victim["user"])
    edit = [t for t in at.text_input if t.label == "Nom complet"][-1]  # formulaire de modification
    edit.input("Nom Corrigé")
    next(b for b in at.button if b.label == "Enregistrer").click().run()
    assert not at.exception
    me = httpx.get(f"{API}/auth/me", headers=_auth_headers(_login(victim["user"]["email"])))
    assert me.json()["data"]["full_name"] == "Nom Corrigé"


def test_admin_deletes_user_from_portal_requires_email():
    victim = _user()
    email = victim["user"]["email"]
    at = _page("views/admin_users.py", _admin())
    _search(at, victim["user"])
    next(t for t in at.text_input if t.key == "delete_confirm").input("mauvais@demo.io")
    next(b for b in at.button if b.label == "Supprimer définitivement").click().run()
    assert "ne correspond pas" in _text(at)
    next(t for t in at.text_input if t.key == "delete_confirm").input(email)
    next(b for b in at.button if b.label == "Supprimer définitivement").click().run()
    assert not at.exception
    assert httpx.post(f"{API}/auth/login", json={"email": email, "password": PWD}).status_code == 401
