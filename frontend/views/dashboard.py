import pandas as pd
import streamlit as st

import api_client as api
from ui import PERIOD_LABELS, WINDOW_LABELS, page_header, plan_badge, show_error, status_badge

page_header("Tableau de bord", "Consommation de vos applications, refus et quotas.")

period = st.radio("Période", list(PERIOD_LABELS), index=1, horizontal=True,
                  format_func=PERIOD_LABELS.get, label_visibility="collapsed")

res = api.get("/usage", params={"period": period})
if not res.ok:
    show_error(res)
    st.stop()
d = res.data
t = d["totals"]
full = d.get("detail_level") == "full"

# ---------------- Indicateurs ----------------
cols = st.columns(5 if full else 4)
cols[0].metric("Appels", t["calls"])
cols[1].metric("Succès", t["success"])
cols[2].metric("Refus (4xx)", t["refused"])
cols[3].metric("Taux de refus", f"{t['refusal_rate']:.1%}")
if full:
    p95 = d["latency_ms"]["p95"]
    cols[4].metric("Latence p95", f"{p95:.1f} ms" if p95 is not None else "—",
                   help="95 % des appels ont été servis en moins de ce temps.")

# ---------------- Quotas ----------------
st.subheader("Quotas consommés")
apps = d["applications"]
if not apps:
    st.info("Aucune application. Créez-en une dans **Applications & clés**.",
            icon=":material/info:")
for app in apps:
    with st.container(border=True):
        head, keys = st.columns([4, 1])
        head.markdown(f"**{app['name']}** {plan_badge(app['plan'])} {status_badge(app['is_active'])}")
        keys.markdown(f":material/key: {app['active_keys']} clé(s) active(s)")
        qcols = st.columns(3)
        for col, (window, q) in zip(qcols, app["quota"].items()):
            if not q["limit"]:
                continue
            ratio = min(1.0, q["ratio"] or 0)
            col.progress(ratio, text=f"{WINDOW_LABELS[window]} : {q['used']} / {q['limit']}")
            if ratio >= 1:
                col.caption(":red[Quota atteint : les appels sont refusés (429)]")
            elif ratio >= 0.8:
                col.caption(":orange[Plus de 80 % consommés]")
st.caption("Compteurs de la fenêtre en cours (minute, heure et jour calendaires, en UTC).")

# ---------------- Activité ----------------
left, right = st.columns([2, 1])
with left:
    st.subheader("Activité")
    if d["timeline"]:
        df = pd.DataFrame(d["timeline"])
        df["bucket"] = pd.to_datetime(df["bucket"]).dt.tz_convert(None)
        df["Acceptés"] = df["calls"] - df["refused"]
        df = df.rename(columns={"refused": "Refusés"}).set_index("bucket")
        st.bar_chart(df[["Acceptés", "Refusés"]], color=["#2563EB", "#DC2626"])
    else:
        st.caption("Aucun appel sur la période.")
with right:
    st.subheader("Refus par raison")
    if d["refusals_by_reason"]:
        st.dataframe(
            pd.DataFrame(d["refusals_by_reason"].items(), columns=["Code", "Nombre"]),
            hide_index=True, use_container_width=True,
        )
    else:
        st.caption("Aucun refus.")

# ---------------- Métriques techniques (développeur) ----------------
if full:
    st.subheader("Performances")
    lat = d["latency_ms"]

    def ms(v):
        return f"{v:.1f} ms" if v is not None else "—"

    c = st.columns(4)
    c[0].metric("Moyenne", ms(lat["avg"]))
    c[1].metric("Passerelle (moy. / p95)", f"{ms(lat['avg_gateway'])} / {ms(lat['p95_gateway'])}",
                help="Authentification de la clé + contrôle du quota.")
    c[2].metric("Inférence IA (moy. / p95)",
                f"{ms(lat['avg_inference'])} / {ms(lat['p95_inference'])}")
    c[3].metric("Maximum", ms(lat["max"]))
    if d["by_endpoint"]:
        st.dataframe(
            pd.DataFrame(d["by_endpoint"]).rename(columns={
                "endpoint": "Endpoint", "calls": "Appels", "refused": "Refus",
                "avg_ms": "Moy. (ms)", "p95_ms": "p95 (ms)"}),
            hide_index=True, use_container_width=True,
        )
else:
    st.info("Les métriques techniques (latences, p95, détail par endpoint) sont réservées "
            "au rôle **Développeur**.", icon=":material/lock:")
