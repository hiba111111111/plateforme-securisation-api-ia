import pandas as pd
import streamlit as st

import api_client as api
from ui import WINDOW_LABELS, page_header, parse_server_timing, show_error

page_header("Bac à sable IA",
            "Testez le service d'analyse de sentiment exactement comme une application : "
            "avec une clé API, soumise aux quotas et journalisée.")

info = api.get("/ai/info", auth=False)
model = info.data if info.ok else {}
status = model.get("status", "inconnu")
status_txt = {"ready": ":green[prêt]", "loading": ":orange[en cours de chargement]",
              "error": ":red[en erreur]", "not_loaded": ":red[désactivé]"}.get(status, status)
st.caption(f"Modèle : `{model.get('model', '?')}` — état : {status_txt}")

EXAMPLES = {
    "Positif": "Le service client a été rapide et très professionnel, je recommande !",
    "Négatif": "Produit arrivé cassé et aucune réponse du support, très déçu.",
    "Neutre / ambigu": "Le colis est arrivé mardi.",
    "Sarcasme": "Bravo, encore une panne, vraiment génial...",
}

api_key = st.text_input(
    "Clé API", type="password", placeholder="sk_xxxxxxxx_...",
    help="Collez une clé générée dans « Applications & clés ». "
         "Elle n'est ni enregistrée ni journalisée.",
)
st.caption("Par sécurité, la clé n'est pas conservée : elle est à recoller après un changement de page.")

ex_cols = st.columns(len(EXAMPLES))
for col, (label, text) in zip(ex_cols, EXAMPLES.items()):
    if col.button(label, use_container_width=True):
        st.session_state["pg_text"] = text

# Streamlit efface l'état d'un widget quand on change de page : on garde le texte à part
if "pg_text" not in st.session_state:
    st.session_state["pg_text"] = st.session_state.get("pg_text_keep", "")
text = st.text_area("Texte à analyser", key="pg_text", height=110,
                    max_chars=model.get("max_text_length", 2000))
st.session_state["pg_text_keep"] = text

if st.button("Analyser", type="primary", icon=":material/send:", disabled=not api_key):
    if not text.strip():
        st.warning("Saisissez un texte.")
        st.stop()
    res = api.call_sentiment(api_key.strip(), text)
    h = res.headers

    if not res.ok:
        show_error(res)
    else:
        p = res.data
        color = {"positive": "green", "negative": "red", "neutral": "gray"}[p["label"]]
        left, right = st.columns([1, 1])
        with left:
            st.markdown(f"### Sentiment : :{color}[{p['label_fr'].upper()}]")
            st.progress(p["confidence"], text=f"Confiance : {p['confidence']:.0%}")
            if p["is_uncertain"]:
                st.warning(p["interpretation"], icon=":material/help:")
            else:
                st.info(p["interpretation"], icon=":material/info:")
        with right:
            scores = pd.DataFrame(
                {"Probabilité": p["scores"].values()},
                index=[{"positive": "positif", "neutral": "neutre", "negative": "négatif"}[k]
                       for k in p["scores"]],
            )
            st.bar_chart(scores, horizontal=True, height=180, color="#4F46E5")

        with st.expander("Limites du modèle", icon=":material/warning:"):
            for lim in p["limitations"]:
                st.markdown(f"- {lim}")

    # Ce que la passerelle a renvoyé (succès comme refus)
    st.divider()
    st.markdown("**Réponse de la passerelle**")
    c = st.columns(4)
    c[0].metric("Code HTTP", res.status)
    if "x-ratelimit-remaining" in h:
        window = WINDOW_LABELS.get(h.get("x-ratelimit-window", ""), "")
        c[1].metric(f"Quota restant ({window.lower()})",
                    f"{h['x-ratelimit-remaining']} / {h['x-ratelimit-limit']}")
    timing = parse_server_timing(h.get("server-timing"))
    if "gateway" in timing:
        c[2].metric("Passerelle", f"{timing['gateway']:.1f} ms",
                    help="Vérification de la clé + contrôle du quota.")
    if "inference" in timing:
        c[3].metric("Inférence IA", f"{timing['inference']:.1f} ms")
    st.caption(f"Request ID : `{h.get('x-request-id', '—')}` · "
               f"temps serveur total : {timing.get('total', 0):.1f} ms")
    if res.ok:
        with st.expander("Réponse JSON brute"):
            st.json(res.data)
elif not api_key:
    st.caption("Saisissez une clé API pour lancer une analyse.")
