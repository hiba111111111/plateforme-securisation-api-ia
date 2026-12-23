"""Portail de la plateforme de gestion et de sécurisation des APIs intelligentes.

Lancement :  cd frontend && streamlit run app.py   (depuis frontend/ : thème de .streamlit/config.toml)
Variable :   API_BASE_URL (défaut http://127.0.0.1:8000/api/v1)

Le menu dépend des permissions renvoyées par l'API (/auth/me) : consommateur,
développeur et administrateur ne voient pas les mêmes pages. Chaque appel
reste de toute façon vérifié côté serveur.
"""
from pathlib import Path

import streamlit as st

import api_client as api
from navigation import visible_pages
from ui import ASSETS, inject_css, user_card

VIEWS = Path(__file__).resolve().parent / "views"

st.set_page_config(page_title="API Security Platform", page_icon=str(ASSETS / "icon.svg"),
                   layout="wide")
inject_css()

import streamlit.components.v1 as components  # noqa: E402


def _apply_cookie() -> None:
    if script := api.cookie_script():
        components.html(script, height=0)


api.restore_session()  # F5 / nouvel onglet : reprend la session (cookie apisec_sid)

if not api.is_logged_in():
    _apply_cookie()
    st.navigation([st.Page(VIEWS / "login.py", title="Connexion", icon=":material/login:")],
                  position="hidden").run()
    st.stop()

user = api.current_user()
sections = {
    section: [st.Page(VIEWS / p.view, title=p.title, icon=p.icon, default=p.default)
              for p in pages]
    for section, pages in visible_pages(user.get("permissions", [])).items()
}
nav = st.navigation(sections)
_apply_cookie()
st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))

with st.sidebar:
    user_card(user)
    if user.get("role") == "consumer":
        st.caption("Le rôle *Développeur* donne accès à l'historique détaillé, "
                   "aux métriques techniques et à la documentation.")
    if st.button("Se déconnecter", icon=":material/logout:", use_container_width=True):
        api.logout()
        st.rerun()

nav.run()
