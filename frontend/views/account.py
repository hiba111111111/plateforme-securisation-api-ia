import streamlit as st

import api_client as api
from ui import ROLE_LABELS, fmt_dt, page_header, show_error

page_header("Mon compte", "Vos informations et votre mot de passe.")

me = api.get("/auth/me")
if not me.ok:
    show_error(me)
    st.stop()
u = me.data

c = st.columns(3)
c[0].metric("Rôle", ROLE_LABELS.get(u["role"], u["role"]))
c[1].metric("Compte créé", fmt_dt(u["created_at"]))
c[2].metric("Dernière connexion", fmt_dt(u.get("last_login_at")))

st.subheader("Changer mon mot de passe")
st.caption("10 caractères minimum, avec une minuscule, une majuscule et un chiffre. "
           "Toutes vos sessions (sur tous vos appareils) seront fermées : vous devrez vous "
           "reconnecter. Si un administrateur vous a donné un mot de passe temporaire, "
           "changez-le ici dès votre connexion.")
with st.form("change_password"):
    current = st.text_input("Mot de passe actuel", type="password", key="pw_current")
    new = st.text_input("Nouveau mot de passe", type="password", key="pw_new")
    confirm = st.text_input("Confirmer le nouveau mot de passe", type="password", key="pw_confirm")
    if st.form_submit_button("Changer le mot de passe", type="primary"):
        if new != confirm:
            st.error("Les deux nouveaux mots de passe ne correspondent pas.")
        else:
            res = api.put("/auth/password", json={"current_password": current, "new_password": new})
            if res.ok:
                api.end_session("Mot de passe modifié : reconnectez-vous avec le nouveau.")
                st.rerun()
            show_error(res)
