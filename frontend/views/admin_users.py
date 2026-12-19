import pandas as pd
import streamlit as st

import api_client as api
from ui import ROLE_LABELS, fmt_dt, page_header, require, role_badge, show_error

require("user:manage")
page_header("Utilisateurs", "Comptes, rôles, suspensions, verrouillages et sessions.")

if msg := st.session_state.pop("users_flash", None):
    st.toast(msg, icon=":material/check:")

f1, f2, f3 = st.columns([2, 1, 1])
search = f1.text_input("Rechercher", placeholder="e-mail ou nom")
role = f2.selectbox("Rôle", [None, *ROLE_LABELS],
                    format_func=lambda r: "Tous" if r is None else ROLE_LABELS[r])
active = f3.selectbox("Statut", [None, True, False],
                      format_func=lambda s: {None: "Tous", True: "Actifs", False: "Suspendus"}[s])

res = api.get("/admin/users", params={"search": search or None, "role": role,
                                      "is_active": active, "page_size": 100})
if not res.ok:
    show_error(res)
    st.stop()
users = res.data["items"]
me = api.current_user()

st.dataframe(pd.DataFrame([{
    "ID": u["id"], "Nom": u["full_name"], "E-mail": u["email"],
    "Rôle": ROLE_LABELS[u["role"]],
    "Statut": "Actif" if u["is_active"] else "Suspendu",
    "Verrouillé": "Oui" if u["locked_until"] else "",
    "Échecs": u["failed_login_attempts"],
    "Dernière connexion": fmt_dt(u["last_login_at"]),
    "Créé": fmt_dt(u["created_at"]),
} for u in users]), hide_index=True, use_container_width=True)

st.subheader("Actions")
labels = {u["id"]: f"{u['email']} — {ROLE_LABELS[u['role']]}" for u in users}
target_id = st.selectbox("Utilisateur", list(labels), index=None,
                         placeholder="Choisir un utilisateur", format_func=labels.get)
if target_id is None:
    st.stop()
target = next(u for u in users if u["id"] == target_id)

is_self = target["id"] == me.get("id")
st.markdown(f"**{target['full_name']}** ({target['email']}) {role_badge(target['role'])} — "
            f"{':green[actif]' if target['is_active'] else ':red[suspendu]'}"
            f"{' — :orange[verrouillé]' if target['locked_until'] else ''}")
if is_self:
    st.info("Vous ne pouvez pas suspendre votre propre compte ni modifier votre propre rôle.",
            icon=":material/info:")


def _run(res, ok_message):
    if res.ok:
        st.session_state["users_flash"] = ok_message
        st.rerun()
    show_error(res)


c1, c2 = st.columns(2)
with c1, st.form("status"):
    if target["is_active"]:
        st.markdown("**Suspendre le compte**")
        st.caption("Coupe immédiatement ses sessions (JWT, refresh tokens) et ses clés API.")
        reason = st.text_input("Motif", max_chars=255)
        confirm = st.checkbox("Je confirme la suspension")
        if st.form_submit_button("Suspendre", type="primary", disabled=is_self):
            if not confirm:
                st.warning("Cochez la confirmation.")
            else:
                _run(api.patch(f"/admin/users/{target['id']}/status",
                               json={"is_active": False, "reason": reason or None}),
                     f"{target['email']} suspendu.")
    else:
        st.markdown("**Réactiver le compte**")
        if st.form_submit_button("Réactiver", type="primary"):
            _run(api.patch(f"/admin/users/{target['id']}/status", json={"is_active": True}),
                 f"{target['email']} réactivé.")

with c2, st.form("role"):
    st.markdown("**Changer le rôle**")
    st.caption("Les sessions en cours sont révoquées : le nouveau rôle s'applique à la reconnexion.")
    new_role = st.selectbox("Nouveau rôle", list(ROLE_LABELS), format_func=ROLE_LABELS.get,
                            index=list(ROLE_LABELS).index(target["role"]))
    if st.form_submit_button("Appliquer", disabled=is_self or new_role == target["role"]):
        _run(api.patch(f"/admin/users/{target['id']}/role", json={"role": new_role}),
             f"Rôle de {target['email']} : {ROLE_LABELS[new_role]}.")

c3, c4 = st.columns(2)
with c3:
    st.markdown("**Déverrouiller**")
    st.caption("Remet à zéro le compteur d'échecs de connexion.")
    if st.button("Déverrouiller", disabled=not target["locked_until"]):
        _run(api.post(f"/admin/users/{target['id']}/unlock"), f"{target['email']} déverrouillé.")
with c4:
    st.markdown("**Révoquer les sessions**")
    st.caption("Déconnecte immédiatement l'utilisateur sur tous ses appareils.")
    if st.button("Révoquer les sessions", disabled=is_self):
        _run(api.post(f"/admin/users/{target['id']}/revoke-sessions"),
             f"Sessions de {target['email']} révoquées.")

with st.expander("Matrice rôles → permissions", icon=":material/table:"):
    matrix = api.get("/admin/permissions")
    if matrix.ok:
        perms = sorted({p for ps in matrix.data.values() for p in ps})
        st.dataframe(pd.DataFrame(
            {ROLE_LABELS[r]: ["✅" if p in matrix.data[r] else "—" for p in perms]
             for r in ("consumer", "developer", "admin")}, index=perms),
            use_container_width=True)
