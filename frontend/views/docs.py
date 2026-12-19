import json

import streamlit as st

import api_client as api
from ui import page_header, require, show_error

require("docs:read")
page_header("Documentation de l'API",
            "Contrat OpenAPI de la plateforme, servi par l'API aux développeurs authentifiés.")

tab_start, tab_ref, tab_codes = st.tabs(["Démarrage rapide", "Référence des endpoints",
                                         "Erreurs & quotas"])

with tab_start:
    st.markdown("""
**1. Créez une application** puis **générez une clé** dans *Applications & clés*.
La clé (`sk_xxxxxxxx_...`) n'est affichée qu'une fois : stockez-la dans une variable
d'environnement, jamais dans le code source ni dans Git.

**2. Appelez le service IA** avec l'en-tête `X-API-Key` :
""")
    st.code(f"""curl -X POST {api.API_BASE_URL}/ai/sentiment \\
  -H "X-API-Key: $API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{{"text": "Ce service est excellent !"}}'""", language="bash")
    st.code(f"""import os, httpx

resp = httpx.post(
    "{api.API_BASE_URL}/ai/sentiment",
    headers={{"X-API-Key": os.environ["API_KEY"]}},
    json={{"text": "Ce service est excellent !"}},
)
if resp.status_code == 429:
    wait = int(resp.headers["Retry-After"])   # quota dépassé : attendre
body = resp.json()
print(body["data"]["label"], body["data"]["confidence"], body["data"]["is_uncertain"])""",
            language="python")
    st.markdown("""
**3. Interprétez la réponse** : `confidence` est une probabilité estimée, **pas une certitude**.
Si `is_uncertain` vaut `true`, faites vérifier le résultat par un humain.
""")

with tab_ref:
    res = api.get("/docs/openapi")
    if not res.ok:
        show_error(res)
    else:
        spec = res.data
        by_tag: dict[str, list] = {}
        for path, methods in spec["paths"].items():
            for method, op in methods.items():
                by_tag.setdefault(op.get("tags", ["Autre"])[0], []).append((method, path, op))

        method_colors = {"get": "blue", "post": "green", "put": "orange", "patch": "violet",
                         "delete": "red"}
        for tag, ops in by_tag.items():
            st.subheader(tag)
            for method, path, op in ops:
                security = ", ".join(next(iter(s)) for s in op.get("security", [])) or "public"
                label = f":{method_colors.get(method, 'gray')}[**{method.upper()}**] `{path}`"
                with st.expander(f"{method.upper()} {path} — {op.get('summary', '')}"):
                    st.markdown(f"{label}  \nAuthentification : `{security}`")
                    params = op.get("parameters", [])
                    if params:
                        st.markdown("**Paramètres**")
                        st.dataframe([{"Nom": p["name"], "Où": p["in"],
                                       "Requis": "oui" if p.get("required") else "non"}
                                      for p in params], hide_index=True)
                    body = op.get("requestBody", {}).get("content", {}).get("application/json")
                    if body:
                        ref = body["schema"].get("$ref", "").rsplit("/", 1)[-1]
                        schema = spec["components"]["schemas"].get(ref, body["schema"])
                        st.markdown(f"**Corps** (`{ref}`)")
                        st.code(json.dumps(schema.get("properties", schema), indent=2,
                                           ensure_ascii=False), language="json")
                    st.markdown("**Réponses** : " + ", ".join(
                        f"`{code}`" for code in op.get("responses", {})))
        if not api.API_ROOT.startswith("https"):
            st.caption(f"Swagger interactif (hors production) : {api.API_ROOT}/docs")

with tab_codes:
    st.markdown("""
Toutes les réponses suivent le même format :
""")
    st.code("""{"success": true,  "data": {...}, "message": "..."}
{"success": false, "error": {"code": "QUOTA_EXCEEDED", "message": "...", "details": []}}""",
            language="json")
    st.dataframe([
        {"Code": "200 / 201 / 204", "Signification": "Succès / ressource créée / sans contenu"},
        {"Code": "401", "Signification": "Clé ou jeton absent, invalide, expiré ou révoqué"},
        {"Code": "403", "Signification": "Permission insuffisante, compte ou application suspendu"},
        {"Code": "404", "Signification": "Ressource inexistante (ou appartenant à un autre utilisateur)"},
        {"Code": "409", "Signification": "Conflit (doublon, limite de clés atteinte)"},
        {"Code": "413", "Signification": "Corps de requête trop volumineux"},
        {"Code": "422", "Signification": "Données invalides (détails dans error.details)"},
        {"Code": "429", "Signification": "Quota ou limite de débit dépassé — voir Retry-After"},
        {"Code": "503", "Signification": "Service IA indisponible ou en cours de chargement"},
    ], hide_index=True, use_container_width=True)
    st.markdown("""
**En-têtes de quota** renvoyés à chaque appel du service IA :

| En-tête | Signification |
|---|---|
| `X-RateLimit-Limit` | Limite de la fenêtre la plus contraignante |
| `X-RateLimit-Remaining` | Appels restants dans cette fenêtre |
| `X-RateLimit-Reset` | Fin de la fenêtre (timestamp Unix) |
| `X-RateLimit-Window` | `minute`, `hour` ou `day` |
| `Retry-After` | Secondes à attendre (en cas de 429) |
| `Server-Timing` | Temps passerelle / inférence / total |
| `X-Request-ID` | Identifiant à communiquer au support |
""")
