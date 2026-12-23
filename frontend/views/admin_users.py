import pandas as pd
import streamlit as st

import api_client as api
from ui import ROLE_LABELS, esc, fmt_dt, page_header, require, role_badge, show_error

require("user:manage")
page_header("Utilisateurs", "Créer, modifier et supprimer des comptes ; rôles, suspensions, "
            "verrouillages et sessions.")

if msg := st.session_state.pop("users_flash", None):
    st.toast(msg, icon=":material/check:")

# ---------------- Créer un compte ----------------
if created := st.session_state.pop("created_user", None):
    st.success(f"Compte {created['email']} créé. Mot de passe temporaire (il ne sera plus "
               "affiché) : transmettez-le par un canal sûr.", icon=":material/person_add:")
    st.code(created["password"], language=None)
with st.expander("Créer un compte", icon=":material/person_add:"):
    with st.form("create_user", clear_on_submit=True):
        n1, n2, n3 = st.columns([2, 2, 1])
        new_name = n1.text_input("Nom complet", max_chars=100)
        new_email = n2.text_input("E-mail", max_chars=255)
        new_user_role = n3.selectbox("Rôle", list(ROLE_LABELS), format_func=ROLE_LABELS.get,
                                     key="create_role")
        st.caption("Un mot de passe temporaire est généré et affiché une seule fois ; "
                   "l'utilisateur le change dans « Mon compte ».")
        if st.form_submit_button("Créer le compte", type="primary"):
            res = api.post("/admin/users", json={"full_name": new_name, "email": new_email,
                                                 "role": new_user_role})
            if res.ok:
                st.session_state["created_user"] = {"email": res.data["user"]["email"],
                                                    "password": res.data["temporary_password"]}
                st.session_state["users_flash"] = f"Compte {res.data['user']['email']} créé."
                st.rerun()
            show_error(res)

f1, f2, f3 = st.columns([2, 1, 1])
search = f1.text_input("Rechercher", placeholder="e-mail ou nom")
role = f2.selectbox("Rôle", [None, *ROLE_LABELS],
                    format_func=lambda r: "Tous" if r is None else ROLE_LABELS[r])
active = f3.selectbox("Statut", [None, True, False],
                      format_func=lambda s: {None: "Tous", True: "Actifs", False: "Suspendus"}[s])

PAGE_SIZE = 50
filters = (search, role, active)
if st.session_state.get("users_filters") != filters:  # filtre changé : retour à la page 1
    st.session_state["users_filters"] = filters
    st.session_state["users_page"] = 1
page = st.session_state.get("users_page", 1)
res = api.get("/admin/users", params={"search": search or None, "role": role,
                                      "is_active": active, "page": page, "page_size": PAGE_SIZE})
if not res.ok:
    show_error(res)
    st.stop()
users = res.data["items"]
pages = max(1, -(-res.data["total"] // PAGE_SIZE))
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

if pages > 1:
    prev_col, info_col, next_col = st.columns([1, 3, 1])
    if prev_col.button("← Précédent", disabled=page <= 1, use_container_width=True):
        st.session_state["users_page"] = page - 1
        st.rerun()
    info_col.markdown(f"<div style='text-align:center'>Page {page} / {pages} — "
                      f"{res.data['total']} utilisateur(s)</div>", unsafe_allow_html=True)
    if next_col.button("Suivant →", disabled=page >= pages, use_container_width=True):
        st.session_state["users_page"] = page + 1
        st.rerun()

st.subheader("Actions")
labels = {u["id"]: f"{u['email']} — {ROLE_LABELS[u['role']]}" for u in users}
target_id = st.selectbox("Utilisateur", list(labels), index=None,
                         placeholder="Choisir un utilisateur", format_func=labels.get)
if target_id is None:
    st.stop()
target = next(u for u in users if u["id"] == target_id)

is_self = target["id"] == me.get("id")
st.markdown(f"**{esc(target['full_name'])}** ({target['email']}) {role_badge(target['role'])} — "
            f"{':green[actif]' if target['is_active'] else ':red[suspendu]'}"
            f"{' — :orange[verrouillé]' if target['locked_until'] else ''}")
if is_self:
    st.info("Vous ne pouvez pas suspendre ni supprimer votre propre compte, ni modifier "
            "votre propre rôle ou e-mail.",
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
    # Dans un formulaire, la case doit être visible avant l'envoi : elle n'est exigée que pour admin
    confirm_admin = st.checkbox("Je confirme (obligatoire pour le rôle Administrateur)")
    if st.form_submit_button("Appliquer", disabled=is_self or new_role == target["role"]):
        if new_role == "admin" and not confirm_admin:
            st.warning("Cochez la case de confirmation pour donner le rôle Administrateur.")
            st.stop()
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

# ---------------- Modifier / supprimer le compte ----------------
c5, c6 = st.columns(2)
with c5, st.form("edit_user"):
    st.markdown("**Modifier le nom ou l'e-mail**")
    st.caption("L'utilisateur se connecte ensuite avec le nouvel e-mail. "
               "Votre propre e-mail ne peut pas être changé ici.")
    edit_name = st.text_input("Nom complet", value=target["full_name"], max_chars=100)
    edit_email = st.text_input("E-mail", value=target["email"], max_chars=255, disabled=is_self)
    if st.form_submit_button("Enregistrer"):
        changes = {}
        if edit_name.strip() != target["full_name"]:
            changes["full_name"] = edit_name
        if not is_self and edit_email.strip().lower() != target["email"]:
            changes["email"] = edit_email
        if not changes:
            st.info("Aucune modification.")
        else:
            _run(api.patch(f"/admin/users/{target['id']}", json=changes),
                 f"Compte {target['email']} modifié.")

with c6, st.form("delete_user"):
    st.markdown("**Supprimer le compte**")
    st.caption("Définitif : supprime le compte, ses applications, clés et quotas. "
               "L'historique d'usage et l'audit sont conservés, anonymisés.")
    del_reason = st.text_input("Motif", max_chars=255, key="delete_reason")
    del_confirm = st.text_input("Tapez l'e-mail du compte pour confirmer", key="delete_confirm")
    if st.form_submit_button("Supprimer définitivement", type="primary", disabled=is_self):
        if del_confirm.strip().lower() != target["email"]:
            st.warning("L'e-mail saisi ne correspond pas.")
        else:
            _run(api.delete(f"/admin/users/{target['id']}",
                            params={"reason": del_reason or None}),
                 f"Compte {target['email']} supprimé.")

with st.expander("Matrice rôles → permissions", icon=":material/table:"):
    matrix = api.get("/admin/permissions")
    if matrix.ok:
        perms = sorted({p for ps in matrix.data.values() for p in ps})
        st.dataframe(pd.DataFrame(
            {ROLE_LABELS[r]: ["✅" if p in matrix.data[r] else "—" for p in perms]
             for r in ("consumer", "developer", "admin")}, index=perms),
            use_container_width=True)

# ---------------- Réinitialisation du mot de passe ----------------
st.markdown("**Réinitialiser le mot de passe**")
st.caption("Génère un mot de passe temporaire, affiché une seule fois. Les sessions de "
           "l'utilisateur sont fermées et son compte déverrouillé. Transmettez-le par un canal "
           "sûr et demandez-lui de le changer dans « Mon compte ».")
if (shown := st.session_state.pop("temp_password", None)) and shown["id"] == target["id"]:
    st.warning("Mot de passe temporaire (il ne sera plus affiché) :", icon=":material/key:")
    st.code(shown["value"], language=None)
with st.form("reset_password"):
    reason = st.text_input("Motif", max_chars=255, placeholder="ex. mot de passe oublié")
    confirm_reset = st.checkbox("Je confirme la réinitialisation")
    if st.form_submit_button("Réinitialiser", disabled=is_self):
        if not confirm_reset:
            st.warning("Cochez la case de confirmation.")
        else:
            res = api.post(f"/admin/users/{target['id']}/reset-password",
                           json={"reason": reason or None})
            if res.ok:
                st.session_state["temp_password"] = {"id": target["id"],
                                                     "value": res.data["temporary_password"]}
                st.session_state["users_flash"] = f"Mot de passe de {target['email']} réinitialisé."
                st.rerun()
            show_error(res)
