import pandas as pd
import streamlit as st

import api_client as api
from ui import fmt_dt, page_header, require, show_error

require("logs:read:own")
page_header("Historique des appels",
            "Chaque appel est tracé : application, clé (préfixe), endpoint, code HTTP, durée. "
            "Aucun secret ni texte analysé n'est conservé.")

is_admin = api.has_perm("usage:read:all")
apps = api.get("/apps", params={"scope": "all" if is_admin else "mine"})
app_options = {a["id"]: a["name"] for a in (apps.data or [])}

f1, f2, f3, f4 = st.columns([2, 1, 2, 1])
app_id = f1.selectbox("Application", [None, *app_options],
                      format_func=lambda i: "Toutes" if i is None else app_options[i])
status_code = f2.selectbox("Code HTTP", [None, 200, 201, 204, 400, 401, 403, 404, 409, 411, 413, 422, 429, 500, 503],
                           format_func=lambda c: "Tous" if c is None else str(c))
error_code = f3.text_input("Code d'erreur", placeholder="ex. QUOTA_EXCEEDED").strip().upper() or None
page_size = f4.selectbox("Par page", [20, 50, 100])

filters = (app_id, status_code, error_code, page_size)
if st.session_state.get("hist_filters") != filters:  # filtre changé : retour à la page 1
    st.session_state["hist_filters"] = filters
    st.session_state["hist_page"] = 1
page = st.session_state.get("hist_page", 1)
res = api.get("/usage/logs", params={
    "page": page, "page_size": page_size, "status_code": status_code, "error_code": error_code,
    "application_id": app_id, "scope": "all" if is_admin and app_id is None else None,
})
if not res.ok:
    show_error(res)
    st.stop()
d = res.data

if not d["items"]:
    st.info("Aucun appel ne correspond à ces filtres.", icon=":material/info:")
    st.stop()

rows = [{
    "Date": fmt_dt(i["timestamp"]),
    "Application": app_options.get(i["application_id"], "—"),
    "Clé": i["key_prefix"] or "—",
    "Endpoint": f"{i['method']} {i['endpoint']}",  # colonnes Auth / Méthode fusionnées : tableau plus étroit
    "Statut": i["status_code"],
    "Erreur": i["error_code"] or "",
    "Durée (ms)": i["duration_ms"],
    "Passerelle (ms)": i["gateway_ms"],
    "Inférence (ms)": i["inference_ms"],
    **({"IP": i.get("client_ip")} if is_admin else {}),
    "Request ID": i["request_id"],
} for i in d["items"]]

df = pd.DataFrame(rows)


def _color_status(v):
    if v >= 500:
        return "color: #DC2626; font-weight: 600"
    if v >= 400:
        return "color: #EA580C; font-weight: 600"
    return "color: #16A34A"


st.dataframe(
    df.style.map(_color_status, subset=["Statut"]).format(
        {"Durée (ms)": "{:.1f}", "Passerelle (ms)": "{:.2f}", "Inférence (ms)": "{:.1f}"},
        na_rep="—"),
    hide_index=True, use_container_width=True,
)

prev_col, info_col, next_col = st.columns([1, 3, 1])
if prev_col.button("← Précédent", disabled=page <= 1, use_container_width=True):
    st.session_state["hist_page"] = page - 1
    st.rerun()
info_col.markdown(f"<div style='text-align:center'>Page {page} / {d['pages']} — "
                  f"{d['total']} appel(s)</div>", unsafe_allow_html=True)
if next_col.button("Suivant →", disabled=page >= d["pages"], use_container_width=True):
    st.session_state["hist_page"] = page + 1
    st.rerun()
