import pandas as pd
import streamlit as st

import api_client as api
from ui import page_header, plan_badge, require, show_error, status_badge

require("app:manage")
page_header("Applications & quotas", "Plans d'abonnement, quotas, suspensions et révocations.")

if msg := st.session_state.pop("apps_admin_flash", None):
    st.toast(msg, icon=":material/check:")

apps_res = api.get("/apps", params={"scope": "all"})
usage_res = api.get("/usage", params={"scope": "all", "period": "day"})
if not apps_res.ok:
    show_error(apps_res)
    st.stop()

# Tous les propriétaires, page par page (l'API renvoie au plus 100 utilisateurs à la fois)
owners: dict[int, str] = {}
page = 1
while True:
    users_res = api.get("/admin/users", params={"page": page, "page_size": 100})
    if not users_res.ok:
        break
    owners.update({u["id"]: u["email"] for u in users_res.data["items"]})
    if page * 100 >= users_res.data["total"]:
        break
    page += 1
usage = {a["id"]: a for a in (usage_res.data or {}).get("applications", [])}
apps = apps_res.data

if not apps:
    st.info("Aucune application sur la plateforme.", icon=":material/info:")
    st.stop()

st.dataframe(pd.DataFrame([{
    "ID": a["id"], "Application": a["name"], "Propriétaire": owners.get(a["owner_id"], a["owner_id"]),
    "Plan": a["plan"], "Statut": "Active" if a["is_active"] else "Suspendue",
    "Clés actives": a["active_keys"],
    "Quota (min / h / jour)": f"{a['quota']['per_minute']} / {a['quota']['per_hour']} / "
                              f"{a['quota']['per_day']}",
    "Appels 24 h": usage.get(a["id"], {}).get("calls_in_period", 0),
    "Conso. minute": 100 * (usage.get(a["id"], {}).get("quota", {}).get("minute", {}).get("ratio") or 0),
} for a in apps]), hide_index=True, use_container_width=True, column_config={
    "Conso. minute": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f%%"),
})

labels = {a["id"]: f"#{a['id']} {a['name']} ({owners.get(a['owner_id'], '?')})" for a in apps}
target_id = st.selectbox("Application", list(labels), index=None,
                         placeholder="Choisir une application", format_func=labels.get)
if target_id is None:
    st.stop()
target = next(a for a in apps if a["id"] == target_id)

st.markdown(f"### {target['name']} {plan_badge(target['plan'])} {status_badge(target['is_active'])}")


def _run(res, ok_message):
    if res.ok:
        st.session_state["apps_admin_flash"] = ok_message
        st.rerun()
    show_error(res)


c1, c2 = st.columns(2)
with c1, st.form("quota"):
    st.markdown("**Quota personnalisé**")
    q = target["quota"]
    per_minute = st.number_input("Par minute", 1, 10_000, q["per_minute"])
    per_hour = st.number_input("Par heure", 1, 1_000_000, q["per_hour"])
    per_day = st.number_input("Par jour", 1, 10_000_000, q["per_day"])
    st.caption("Contrainte : minute ≤ heure ≤ jour. Effet immédiat.")
    if st.form_submit_button("Enregistrer le quota", type="primary"):
        _run(api.put(f"/quotas/{target['id']}", json={
            "per_minute": per_minute, "per_hour": per_hour, "per_day": per_day}),
             f"Quota de {target['name']} mis à jour.")

with c2, st.form("plan"):
    st.markdown("**Plan d'abonnement**")
    plans = ["free", "pro", "enterprise"]
    plan = st.selectbox("Plan", plans, index=plans.index(target["plan"]), format_func=str.upper)
    apply_default = st.checkbox("Appliquer le quota par défaut du plan", value=True)
    st.caption("Free : 10/min · Pro : 60/min · Enterprise : 300/min")
    if st.form_submit_button("Changer de plan"):
        _run(api.patch(f"/admin/apps/{target['id']}/plan",
                       json={"plan": plan, "apply_default_quota": apply_default}),
             f"{target['name']} : plan {plan.upper()}.")

c3, c4 = st.columns(2)
with c3, st.form("app_status"):
    if target["is_active"]:
        st.markdown("**Suspendre l'application**")
        st.caption("Toutes ses clés sont refusées (403) jusqu'à réactivation.")
        reason = st.text_input("Motif", max_chars=255)
        confirm = st.checkbox("Je confirme la suspension")
        if st.form_submit_button("Suspendre"):
            if not confirm:
                st.warning("Cochez la case de confirmation.")
                st.stop()
            _run(api.patch(f"/admin/apps/{target['id']}/status",
                           json={"is_active": False, "reason": reason or None}),
                 f"{target['name']} suspendue.")
    else:
        st.markdown("**Réactiver l'application**")
        if st.form_submit_button("Réactiver", type="primary"):
            _run(api.patch(f"/admin/apps/{target['id']}/status", json={"is_active": True}),
                 f"{target['name']} réactivée.")

with c4, st.form("revoke_all"):
    st.markdown("**Révoquer toutes les clés**")
    st.caption("Irréversible : le propriétaire devra générer de nouvelles clés.")
    confirm = st.checkbox("Je confirme la révocation de toutes les clés")
    if st.form_submit_button("Révoquer", disabled=target["active_keys"] == 0):
        if not confirm:
            st.warning("Cochez la confirmation.")
        else:
            res = api.post(f"/admin/apps/{target['id']}/revoke-keys")
            if res.ok:
                st.session_state["apps_admin_flash"] = f"{res.data['revoked']} clé(s) révoquée(s)."
                st.rerun()
            show_error(res)

# ---------------- Suppression ----------------
with st.form("delete_app"):
    st.markdown("**Supprimer l'application**")
    st.caption("Irréversible : l'application, ses clés et son quota sont supprimés. L'historique "
               "des appels est conservé. L'action est inscrite au journal d'audit.")
    reason = st.text_input("Motif (obligatoire)", max_chars=255, key="del_reason")
    typed = st.text_input(f"Tapez le nom de l'application pour confirmer : {target['name']}",
                          key="del_confirm")
    if st.form_submit_button("Supprimer définitivement"):
        if not reason.strip():
            st.warning("Indiquez un motif.")
        elif typed.strip() != target["name"]:
            st.warning("Le nom saisi ne correspond pas.")
        else:
            res = api.delete(f"/apps/{target['id']}", params={"reason": reason.strip()})
            if res.ok:
                st.session_state["apps_admin_flash"] = f"Application {target['name']} supprimée."
                st.rerun()
            show_error(res)
