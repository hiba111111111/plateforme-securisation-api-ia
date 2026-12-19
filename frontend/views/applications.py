from collections import defaultdict

import pandas as pd
import streamlit as st

import api_client as api
from ui import fmt_dt, page_header, plan_badge, show_error, status_badge

page_header("Applications & clés", "Créez des applications et gérez leurs clés d'accès.")

# ---------------- Affichage UNIQUE d'une clé nouvellement créée ----------------
# pop() : la clé est retirée de la session dès ce premier affichage. À la prochaine
# interaction, elle disparaît définitivement (le serveur ne la connaît plus en clair).
if new_key := st.session_state.pop("new_key", None):
    with st.container(border=True):
        st.success(f"Clé **{new_key['name']}** créée pour **{new_key['app']}**.",
                   icon=":material/check_circle:")
        st.warning("Copiez cette clé maintenant : elle ne sera **plus jamais affichée**. "
                   "En cas de perte, révoquez-la et créez-en une autre.", icon=":material/warning:")
        st.code(new_key["raw"], language=None)
        st.button("J'ai copié la clé", type="primary")

if msg := st.session_state.pop("apps_flash", None):
    st.toast(msg, icon=":material/check:")

# ---------------- Création d'application ----------------
with st.expander("Nouvelle application", icon=":material/add:"):
    with st.form("create_app", clear_on_submit=True):
        name = st.text_input("Nom", max_chars=100, placeholder="ex. Chatbot RH")
        description = st.text_area("Description (optionnelle)", max_chars=500)
        if st.form_submit_button("Créer", type="primary"):
            res = api.post("/apps", json={"name": name, "description": description or None})
            if res.ok:
                st.session_state["apps_flash"] = f"Application « {name} » créée (plan Free)."
                st.rerun()
            show_error(res)

apps_res = api.get("/apps")
keys_res = api.get("/keys")
if not apps_res.ok:
    show_error(apps_res)
    st.stop()

keys_by_app = defaultdict(list)
for k in keys_res.data or []:
    keys_by_app[k["application_id"]].append(k)

if not apps_res.data:
    st.info("Vous n'avez pas encore d'application.", icon=":material/info:")

for app in apps_res.data:
    q = app["quota"] or {}
    with st.container(border=True):
        st.markdown(f"### {app['name']} {plan_badge(app['plan'])} {status_badge(app['is_active'])}")
        if app["description"]:
            st.caption(app["description"])
        st.caption(f"Quota : {q.get('per_minute')}/min · {q.get('per_hour')}/h · "
                   f"{q.get('per_day')}/jour — créée le {fmt_dt(app['created_at'])}")

        keys = keys_by_app.get(app["id"], [])
        if keys:
            df = pd.DataFrame([{
                "Préfixe": k["prefix"],
                "Nom": k["name"],
                "Statut": "Active" if k["status"] == "active" else "Révoquée",
                "Créée": fmt_dt(k["created_at"]),
                "Expire": fmt_dt(k["expires_at"]) if k["expires_at"] else "Jamais",
                "Dernière utilisation": fmt_dt(k["last_used_at"]),
            } for k in keys])
            st.dataframe(df, hide_index=True, use_container_width=True)
        else:
            st.caption("Aucune clé.")

        create_col, revoke_col = st.columns(2)

        with create_col, st.form(f"key_{app['id']}", clear_on_submit=True):
            st.markdown("**Générer une clé**")
            key_name = st.text_input("Nom de la clé", max_chars=100, placeholder="ex. production",
                                     key=f"kn_{app['id']}")
            expiry = st.selectbox("Expiration", [None, 30, 90, 365], key=f"ke_{app['id']}",
                                  format_func=lambda d: "Jamais" if d is None else f"{d} jours")
            if st.form_submit_button("Générer", disabled=not app["is_active"]):
                res = api.post("/keys", json={"application_id": app["id"], "name": key_name,
                                              "expires_in_days": expiry})
                if res.ok:
                    st.session_state["new_key"] = {"raw": res.data["api_key"], "name": key_name,
                                                   "app": app["name"]}
                    st.rerun()
                show_error(res)

        active = [k for k in keys if k["status"] == "active"]
        with revoke_col, st.form(f"revoke_{app['id']}"):
            st.markdown("**Révoquer une clé**")
            labels = {k["id"]: f"{k['prefix']} — {k['name']}" for k in active}
            # Invite constante : Streamlit conserve celle du premier rendu tant que la clé
            # du widget ne change pas (elle affichait « Aucune clé active » après création).
            target_id = st.selectbox("Clé", list(labels), key=f"kr_{app['id']}",
                                     format_func=labels.get, placeholder="Choisir une clé",
                                     index=None)
            if not active:
                st.caption("Aucune clé active.")
            target = next((k for k in active if k["id"] == target_id), None)
            confirm = st.checkbox("Je confirme : les appels avec cette clé seront refusés "
                                  "immédiatement.", key=f"kc_{app['id']}")
            if st.form_submit_button("Révoquer", disabled=not active):
                if target is None or not confirm:
                    st.warning("Choisissez une clé et cochez la confirmation.")
                else:
                    res = api.delete(f"/keys/{target['id']}")
                    if res.ok:
                        st.session_state["apps_flash"] = f"Clé {target['prefix']} révoquée."
                        st.rerun()
                    show_error(res)
