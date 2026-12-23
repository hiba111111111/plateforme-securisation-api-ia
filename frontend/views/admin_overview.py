import pandas as pd
import streamlit as st

import api_client as api
from ui import PLAN_LABELS, ROLE_LABELS, activity_chart, page_header, require, show_error

require("usage:read:all")
page_header("Vue d'ensemble", "Supervision globale de la plateforme (24 dernières heures).")

res = api.get("/admin/stats")
if not res.ok:
    show_error(res)
    st.stop()
d = res.data
u, a, k = d["users"], d["applications"], d["api_keys"]
usage = d["usage_24h"]

c = st.columns(4)
c[0].metric("Utilisateurs", u["total"], help=f"{u['active']} actifs")
c[1].metric("Comptes suspendus", u["suspended"])
c[2].metric("Comptes verrouillés", u["locked"], help="Verrouillage après échecs de connexion")
c[3].metric("Applications", a["total"], help=f"{a['suspended']} suspendue(s)")
c = st.columns(4)
c[0].metric("Clés actives", k["active"])
c[1].metric("Clés révoquées", k["revoked"])
c[2].metric("Clés expirées", k["expired"])
c[3].metric("Appels (24 h)", usage["totals"]["calls"])

c = st.columns(4)
c[0].metric("Refus (24 h)", usage["totals"]["refused"])
c[1].metric("Taux de refus", f"{usage['totals']['refusal_rate']:.1%}")
c[2].metric("Erreurs 5xx", usage["totals"]["errors"])
p95 = usage["latency_ms"]["p95"]
c[3].metric("Latence p95", f"{p95:.1f} ms" if p95 is not None else "—")

left, right = st.columns(2)
with left:
    st.subheader("Rôles")
    st.bar_chart(pd.Series({ROLE_LABELS.get(r, r): n for r, n in u["by_role"].items()},
                           name="Utilisateurs"), color="#4F46E5")
with right:
    st.subheader("Plans")
    st.bar_chart(pd.Series({PLAN_LABELS.get(p, p): n for p, n in a["by_plan"].items()},
                           name="Applications"), color="#0EA5E9")

full = api.get("/usage", params={"scope": "all", "period": "day"})
if full.ok:
    f = full.data
    st.subheader("Activité (24 h)")
    if f["timeline"]:
        activity_chart(f["timeline"])

    left, right = st.columns(2)
    with left:
        st.subheader("Applications les plus actives")
        top = sorted(f["applications"], key=lambda x: -x["calls_in_period"])[:10]
        if top:
            st.dataframe(pd.DataFrame([{
                "Application": x["name"], "Plan": PLAN_LABELS.get(x["plan"], x["plan"]), "Appels": x["calls_in_period"],
                "Quota jour": round(100 * (x["quota"]["day"]["ratio"] or 0), 1),  # en %
            } for x in top]), hide_index=True, use_container_width=True, column_config={
                "Quota jour": st.column_config.ProgressColumn(
                    "Quota jour", min_value=0, max_value=100, format="%.0f%%"),
            })
    with right:
        st.subheader("Refus par raison")
        if usage["refusals_by_reason"]:
            st.bar_chart(pd.Series(usage["refusals_by_reason"], name="Refus"), horizontal=True, color="#EF4444")
        else:
            st.caption("Aucun refus.")

if usage["by_endpoint"]:
    st.subheader("Endpoints")
    st.dataframe(pd.DataFrame(usage["by_endpoint"]).rename(columns={
        "endpoint": "Endpoint", "calls": "Appels", "refused": "Refus",
        "avg_ms": "Moy. (ms)", "p95_ms": "p95 (ms)"}), hide_index=True, use_container_width=True)
