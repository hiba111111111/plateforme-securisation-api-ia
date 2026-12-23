import pandas as pd
import streamlit as st

import api_client as api
from ui import fmt_dt, page_header, require, show_error

require("user:manage")
page_header("Journal d'audit", "Qui a fait quoi, sur qui, pourquoi et quand (actions d'administration).")

ACTIONS = {
    "create_user": "Création de compte", "update_user": "Modification de compte",
    "delete_user": "Suppression de compte",
    "suspend_user": "Suspension de compte", "activate_user": "Réactivation de compte",
    "change_role": "Changement de rôle", "unlock_user": "Déverrouillage",
    "revoke_sessions": "Révocation des sessions", "reset_password": "Réinitialisation du mot de passe",
    "suspend_app": "Suspension d'application", "activate_app": "Réactivation d'application",
    "change_plan": "Changement de plan", "update_quota": "Modification de quota",
    "revoke_all_keys": "Révocation de toutes les clés", "delete_app": "Suppression d'application",
}
PAGE_SIZE = 50

action = st.selectbox("Action", [None, *ACTIONS],
                      format_func=lambda a: "Toutes" if a is None else ACTIONS[a])
if st.session_state.get("audit_filter") != action:  # filtre changé : retour à la page 1
    st.session_state["audit_filter"] = action
    st.session_state["audit_page"] = 1
page = st.session_state.get("audit_page", 1)

res = api.get("/admin/audit", params={"page": page, "page_size": PAGE_SIZE, "action": action})
if not res.ok:
    show_error(res)
    st.stop()
d = res.data
if not d["items"]:
    st.info("Aucune action d'administration enregistrée.", icon=":material/info:")
    st.stop()

st.dataframe(pd.DataFrame([{
    "Date": fmt_dt(i["created_at"]),
    "Administrateur": i["admin_email"],
    "Action": ACTIONS.get(i["action"], i["action"]),
    "Cible": f"{'Compte' if i['target_type'] == 'user' else 'Application'} · {i['target_label'] or '—'}",
    "Motif": i["reason"] or "",
    "Détails": i["details"] or "",
} for i in d["items"]]), hide_index=True, use_container_width=True)

pages = max(1, -(-d["total"] // PAGE_SIZE))
if pages > 1:
    prev_col, info_col, next_col = st.columns([1, 3, 1])
    if prev_col.button("← Précédent", disabled=page <= 1, use_container_width=True):
        st.session_state["audit_page"] = page - 1
        st.rerun()
    info_col.markdown(f"<div style='text-align:center'>Page {page} / {pages} — {d['total']} action(s)"
                      "</div>", unsafe_allow_html=True)
    if next_col.button("Suivant →", disabled=page >= pages, use_container_width=True):
        st.session_state["audit_page"] = page + 1
        st.rerun()
