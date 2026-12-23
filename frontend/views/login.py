import streamlit as st

import api_client as api
from ui import show_error, svg_data_uri

_, center, _ = st.columns([1, 2, 1])

with center:
    st.markdown(
        f'<div class="lg-hero"><img src="{svg_data_uri("icon.svg")}" alt="">'
        '<h1>API Security Platform</h1>'
        "<p>Portail de gestion et de sécurisation des APIs intelligentes</p></div>"
        '<div class="lg-feats">'
        "<div class=\"lg-feat\"><i>1</i><b>Accès contrôlé</b>JWT, rôles et permissions</div>"
        "<div class=\"lg-feat\"><i>2</i><b>Clés &amp; quotas</b>Clés API révocables, plans Free / Pro</div>"
        "<div class=\"lg-feat\"><i>3</i><b>Supervision</b>Appels, refus et latences en temps réel</div>"
        "</div>",
        unsafe_allow_html=True)

    if flash := st.session_state.pop("flash", None):
        st.warning(flash, icon=":material/info:")

    tab_login, tab_register = st.tabs(["Connexion", "Créer un compte"])

    with tab_login:
        with st.form("login"):
            email = st.text_input("E-mail", autocomplete="email")
            password = st.text_input("Mot de passe", type="password",
                                     autocomplete="current-password")
            submitted = st.form_submit_button("Se connecter", type="primary",
                                              use_container_width=True)
        if submitted:
            if not email or not password:
                st.warning("Renseignez l'e-mail et le mot de passe.")
            else:
                res = api.login(email, password)
                if res.ok:
                    st.rerun()
                show_error(res)

    with tab_register:
        with st.form("register", clear_on_submit=False):
            full_name = st.text_input("Nom complet")
            r_email = st.text_input("E-mail ", autocomplete="email")
            role = st.radio(
                "Profil",
                options=["consumer", "developer"],
                format_func=lambda r: {
                    "consumer": "Consommateur : je crée des applications et utilise des clés",
                    "developer": "Développeur : j'ai aussi besoin de la documentation, "
                                 "des métriques et de l'historique détaillé",
                }[r],
            )
            r_password = st.text_input("Mot de passe", type="password",
                                       autocomplete="new-password",
                                       help="10 caractères minimum, avec une majuscule, "
                                            "une minuscule et un chiffre.")
            confirm = st.text_input("Confirmer le mot de passe", type="password",
                                    autocomplete="new-password")
            created = st.form_submit_button("Créer mon compte", use_container_width=True)
        if created:
            if r_password != confirm:
                st.error("Les mots de passe ne correspondent pas.")
            else:
                res = api.register(full_name, r_email, r_password, role)
                if res.ok:
                    st.success("Compte créé. Vous pouvez maintenant vous connecter.",
                               icon=":material/check_circle:")
                else:
                    show_error(res)
        st.caption("Le rôle administrateur ne peut pas être choisi à l'inscription.")

    health = api.get("/health", auth=False)
    st.caption(f"API : {':green[en ligne]' if health.ok else ':red[hors ligne]'} · "
               f"`{api.API_BASE_URL}` · EMSI Rabat — Groupe 13")
