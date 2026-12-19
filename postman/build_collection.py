"""Génère la collection Postman (postman/API_Security_Platform.postman_collection.json).

La collection est autonome : elle crée ses propres comptes (suffixe aléatoire),
enchaîne les requêtes en mémorisant jetons et identifiants, et vérifie chaque
réponse (code HTTP, format JSON, en-têtes de sécurité, absence de secret).

    python postman/build_collection.py
    npx newman run postman/API_Security_Platform.postman_collection.json \
        -e postman/local.postman_environment.json \
        --env-var adminEmail=... --env-var adminPassword=...
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PWD = "Postman-Passw0rd"

COMMON_TESTS = [
    "pm.test('Réponse JSON au format unifié', () => {",
    "  if (pm.response.code === 204) return;",
    "  const b = pm.response.json();",
    "  pm.expect(b).to.have.property('success');",
    "  if (b.success) { pm.expect(b).to.have.property('data'); }",
    "  else { pm.expect(b.error).to.include.keys('code', 'message', 'details'); }",
    "});",
    "pm.test('En-têtes de sécurité et traçabilité', () => {",
    "  pm.response.to.have.header('X-Request-ID');",
    "  pm.expect(pm.response.headers.get('X-Content-Type-Options')).to.eql('nosniff');",
    "});",
]


def req(name, method, path, *, body=None, auth=None, api_key=None, tests=(), pre=(),
        status=None, desc=""):
    headers = [{"key": "Content-Type", "value": "application/json"}] if body is not None else []
    if auth:
        headers.append({"key": "Authorization", "value": f"Bearer {{{{{auth}}}}}"})
    if api_key:
        headers.append({"key": "X-API-Key", "value": f"{{{{{api_key}}}}}"})
    exec_tests = []
    if status is not None:
        codes = status if isinstance(status, list) else [status]
        exec_tests += [f"pm.test('HTTP {'/'.join(map(str, codes))}', () => "
                       f"pm.expect(pm.response.code).to.be.oneOf({codes}));"]
    exec_tests += list(tests) + COMMON_TESTS
    item = {
        "name": name,
        "request": {
            "method": method,
            "header": headers,
            "url": {"raw": "{{baseUrl}}" + path, "host": ["{{baseUrl}}"],
                    "path": [p for p in path.split("?")[0].strip("/").split("/")]},
            "description": desc,
        },
        "event": [{"listen": "test", "script": {"type": "text/javascript", "exec": exec_tests}}],
    }
    if "?" in path:
        q = path.split("?", 1)[1]
        item["request"]["url"]["query"] = [
            {"key": kv.split("=")[0], "value": kv.split("=")[1]} for kv in q.split("&")]
    if body is not None:
        item["request"]["body"] = {"mode": "raw", "raw": json.dumps(body, ensure_ascii=False,
                                                                     indent=2)}
    if pre:
        item["event"].append({"listen": "prerequest",
                              "script": {"type": "text/javascript", "exec": list(pre)}})
    return item


def err(code):
    return f"pm.test('Code erreur {code}', () => pm.expect(pm.response.json().error.code).to.eql('{code}'));"


def save(var, expr):
    return f"pm.collectionVariables.set('{var}', {expr});"


folders = []

# ------------------------------------------------------------------ 0. Santé
folders.append({"name": "0. Santé", "item": [
    req("Santé de l'API", "GET", "/health", status=200,
        pre=["if (!pm.collectionVariables.get('runId')) "
             "pm.collectionVariables.set('runId', Date.now().toString(36));"]),
]})

# ------------------------------------------------------------------ 1. Authentification
folders.append({"name": "1. Authentification", "item": [
    req("Inscription consommateur", "POST", "/auth/register", status=201,
        body={"email": "conso-{{runId}}@demo.io", "full_name": "Conso Postman", "password": PWD},
        tests=["pm.test('Rôle consumer, pas de mot de passe renvoyé', () => {",
               "  const d = pm.response.json().data;",
               "  pm.expect(d.role).to.eql('consumer');",
               "  pm.expect(JSON.stringify(d)).to.not.include('password');",
               "});", save("consumerId", "pm.response.json().data.id")]),
    req("Inscription — e-mail déjà utilisé", "POST", "/auth/register", status=409,
        body={"email": "conso-{{runId}}@demo.io", "full_name": "Doublon", "password": PWD},
        tests=[err("EMAIL_ALREADY_EXISTS")]),
    req("Inscription — mot de passe faible", "POST", "/auth/register", status=422,
        body={"email": "weak-{{runId}}@demo.io", "full_name": "Weak", "password": "abc"},
        tests=[err("VALIDATION_ERROR"),
               "pm.test('Détails par champ', () => "
               "pm.expect(pm.response.json().error.details[0].field).to.eql('password'));"]),
    req("Inscription — rôle admin refusé", "POST", "/auth/register", status=422,
        body={"email": "evil-{{runId}}@demo.io", "full_name": "Evil", "password": PWD,
              "role": "admin"}, tests=[err("VALIDATION_ERROR")]),
    req("Inscription développeur", "POST", "/auth/register", status=201,
        body={"email": "dev-{{runId}}@demo.io", "full_name": "Dev Postman", "password": PWD,
              "role": "developer"}),
    req("Connexion — mot de passe incorrect", "POST", "/auth/login", status=401,
        body={"email": "conso-{{runId}}@demo.io", "password": "Wrong-Passw0rd"},
        tests=[err("INVALID_CREDENTIALS")]),
    req("Connexion — e-mail inconnu (même réponse)", "POST", "/auth/login", status=401,
        body={"email": "nobody-{{runId}}@demo.io", "password": PWD},
        tests=[err("INVALID_CREDENTIALS")]),
    req("Connexion consommateur", "POST", "/auth/login", status=200,
        body={"email": "conso-{{runId}}@demo.io", "password": PWD},
        tests=["const d = pm.response.json().data;",
               "pm.test('Jetons et expiration', () => {",
               "  pm.expect(d.token_type).to.eql('bearer');",
               "  pm.expect(d.expires_in).to.be.above(0);",
               "});",
               "pm.test('Réponse non mise en cache', () => "
               "pm.expect(pm.response.headers.get('Cache-Control')).to.include('no-store'));",
               save("consumerToken", "d.access_token"), save("consumerRefresh", "d.refresh_token")]),
    req("Connexion développeur", "POST", "/auth/login", status=200,
        body={"email": "dev-{{runId}}@demo.io", "password": PWD},
        tests=[save("devToken", "pm.response.json().data.access_token"),
               save("devRefresh", "pm.response.json().data.refresh_token")]),
    req("Profil (JWT valide)", "GET", "/auth/me", auth="consumerToken", status=200,
        tests=["pm.test('Permissions du consommateur', () => {",
               "  const p = pm.response.json().data.permissions;",
               "  pm.expect(p).to.include('key:create:own');",
               "  pm.expect(p).to.not.include('logs:read:own');",
               "});"]),
    req("Profil sans jeton", "GET", "/auth/me", status=401, tests=[err("UNAUTHORIZED")]),
    req("Profil avec jeton falsifié", "GET", "/auth/me", status=401,
        pre=["pm.request.headers.upsert({key: 'Authorization', value: 'Bearer ' + "
             "'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIiwicm9sZSI6ImFkbWluIn0.forged'});"],
        tests=[err("INVALID_TOKEN")]),
    req("Renouvellement (rotation)", "POST", "/auth/refresh", status=200,
        body={"refresh_token": "{{devRefresh}}"},
        tests=["const d = pm.response.json().data;",
               "pm.test('Nouveau refresh token', () => "
               "pm.expect(d.refresh_token).to.not.eql(pm.collectionVariables.get('devRefresh')));",
               save("oldDevRefresh", "pm.collectionVariables.get('devRefresh')"),
               save("devRefresh", "d.refresh_token"), save("devToken", "d.access_token")]),
    req("Réutilisation d'un refresh token consommé", "POST", "/auth/refresh", status=401,
        body={"refresh_token": "{{oldDevRefresh}}"}, tests=[err("INVALID_REFRESH_TOKEN")],
        desc="Détection de vol : toute la famille de jetons est révoquée."),
]})

# ------------------------------------------------------------------ 2. Applications & clés
folders.append({"name": "2. Applications & clés", "item": [
    req("Créer une application", "POST", "/apps", auth="consumerToken", status=201,
        body={"name": "Postman App {{runId}}", "description": "Collection de tests"},
        tests=["const d = pm.response.json().data;",
               "pm.test('Plan Free et quota par défaut', () => {",
               "  pm.expect(d.plan).to.eql('free');",
               "  pm.expect(d.quota.per_minute).to.eql(10);",
               "});", save("appId", "d.id")]),
    req("Créer une application — nom déjà utilisé", "POST", "/apps", auth="consumerToken",
        status=409, body={"name": "Postman App {{runId}}"}, tests=[err("APP_NAME_EXISTS")]),
    req("Créer une application — plan imposé refusé", "POST", "/apps", auth="consumerToken",
        status=422, body={"name": "Hack {{runId}}", "plan": "enterprise"}),
    req("Générer une clé API", "POST", "/keys", auth="consumerToken", status=201,
        body={"application_id": "{{appId}}", "name": "postman", "expires_in_days": 30},
        tests=["const d = pm.response.json().data;",
               "pm.test('Clé affichée une fois, format sk_', () => {",
               "  pm.expect(d.api_key).to.match(/^sk_[0-9a-f]{8}_[A-Za-z0-9_-]{43}$/);",
               "  pm.expect(d.api_key.startsWith(d.key.prefix)).to.be.true;",
               "});",
               "pm.test('Cache-Control: no-store', () => "
               "pm.expect(pm.response.headers.get('Cache-Control')).to.include('no-store'));",
               save("apiKey", "d.api_key"), save("keyId", "d.key.id")]),
    req("Lister mes clés (préfixe uniquement)", "GET", "/keys", auth="consumerToken", status=200,
        tests=["pm.test('La clé complète n\\'est jamais réaffichée', () => {",
               "  pm.expect(pm.response.text()).to.not.include(pm.collectionVariables.get('apiKey'));",
               "  pm.expect(pm.response.text()).to.not.include('key_hash');",
               "});"]),
    req("Accès horizontal — lire l'application d'autrui", "GET", "/apps/{{appId}}",
        auth="devToken", status=404, tests=[err("APPLICATION_NOT_FOUND")]),
    req("Accès horizontal — révoquer la clé d'autrui", "DELETE", "/keys/{{keyId}}",
        auth="devToken", status=404, tests=[err("KEY_NOT_FOUND")]),
]})

# ------------------------------------------------------------------ 3. Service IA
folders.append({"name": "3. Service IA (clé API)", "item": [
    req("Analyse sans clé", "POST", "/ai/sentiment", status=401,
        body={"text": "Ce service est excellent !"}, tests=[err("API_KEY_MISSING")]),
    req("Analyse avec clé invalide", "POST", "/ai/sentiment", status=401,
        pre=["pm.request.headers.upsert({key: 'X-API-Key', value: 'sk_00000000_' + 'a'.repeat(43)});"],
        body={"text": "Ce service est excellent !"}, tests=[err("INVALID_API_KEY")]),
    req("Analyse avec JWT au lieu d'une clé", "POST", "/ai/sentiment", auth="consumerToken",
        status=401, body={"text": "Ce service est excellent !"}),
    req("Analyse de sentiment", "POST", "/ai/sentiment", api_key="apiKey", status=200,
        body={"text": "Ce service est excellent, je recommande !"},
        tests=["const d = pm.response.json().data;",
               "pm.test('Prédiction avec ses limites', () => {",
               "  pm.expect(['positive','neutral','negative']).to.include(d.label);",
               "  pm.expect(d.confidence).to.be.within(0, 1);",
               "  pm.expect(d).to.have.property('is_uncertain');",
               "  pm.expect(d.limitations).to.be.an('array').that.is.not.empty;",
               "});",
               "pm.test('En-têtes de quota et de temps', () => {",
               "  pm.response.to.have.header('X-RateLimit-Remaining');",
               "  pm.expect(pm.response.headers.get('Server-Timing')).to.include('gateway');",
               "});"]),
    req("Analyse — texte vide", "POST", "/ai/sentiment", api_key="apiKey", status=422,
        body={"text": "   "}, tests=[err("VALIDATION_ERROR")]),
    req("Description du modèle (public)", "GET", "/ai/info", status=200),
]})

# ------------------------------------------------------------------ 4. Quotas & administration
folders.append({"name": "4. Quotas & administration", "item": [
    req("Connexion administrateur", "POST", "/auth/login", status=200,
        body={"email": "{{adminEmail}}", "password": "{{adminPassword}}"},
        tests=["const isAdmin = pm.response.code === 200 && "
               "pm.response.json().data.user.role === 'admin';",
               "pm.test('Rôle admin (adminEmail doit être le ADMIN_EMAIL du .env)', () => "
               "pm.expect(isAdmin, 'le compte fourni n\\'est pas administrateur').to.be.true);",
               "if (!isAdmin) {",
               "  console.error('ARRÊT : adminEmail / adminPassword ne désignent pas le compte "
               "administrateur (ADMIN_EMAIL du .env). La suite dépend de ce compte.');",
               "  pm.execution.setNextRequest(null);",
               "} else {",
               "  " + save("adminToken", "pm.response.json().data.access_token"),
               "}"]),
    req("Escalade verticale — consommateur modifie un quota", "PUT", "/quotas/{{appId}}",
        auth="consumerToken", status=403,
        body={"per_minute": 9999, "per_hour": 99999, "per_day": 999999},
        tests=[err("FORBIDDEN")]),
    req("Quota incohérent refusé", "PUT", "/quotas/{{appId}}", auth="adminToken", status=422,
        body={"per_minute": 100, "per_hour": 10, "per_day": 1000}),
    req("Admin : quota à 1 appel / minute", "PUT", "/quotas/{{appId}}", auth="adminToken",
        status=200, body={"per_minute": 1, "per_hour": 100, "per_day": 1000}),
    req("Appel (consomme le quota)", "POST", "/ai/sentiment", api_key="apiKey",
        status=[200, 429], body={"text": "Premier appel"}),
    req("Quota dépassé → 429", "POST", "/ai/sentiment", api_key="apiKey", status=429,
        body={"text": "Deuxième appel"},
        tests=[err("QUOTA_EXCEEDED"),
               "pm.test('Retry-After et X-RateLimit-Remaining = 0', () => {",
               "  pm.expect(Number(pm.response.headers.get('Retry-After'))).to.be.above(0);",
               "  pm.expect(pm.response.headers.get('X-RateLimit-Remaining')).to.eql('0');",
               "});"]),
    req("Admin : rétablir le quota", "PUT", "/quotas/{{appId}}", auth="adminToken", status=200,
        body={"per_minute": 60, "per_hour": 1000, "per_day": 10000}),
    req("Admin : passer l'application en Pro", "PATCH", "/admin/apps/{{appId}}/plan",
        auth="adminToken", status=200, body={"plan": "pro"},
        tests=["pm.test('Quota Pro appliqué', () => "
               "pm.expect(pm.response.json().data.quota.per_minute).to.eql(60));"]),
    req("Admin : vue d'ensemble", "GET", "/admin/stats", auth="adminToken", status=200),
    req("Admin : matrice RBAC", "GET", "/admin/permissions", auth="adminToken", status=200,
        tests=["pm.test('Consommateur ⊂ développeur', () => {",
               "  const m = pm.response.json().data;",
               "  m.consumer.forEach(p => pm.expect(m.developer).to.include(p));",
               "});"]),
]})

# ------------------------------------------------------------------ 5. Rôles
folders.append({"name": "5. Rôles consommateur / développeur", "item": [
    req("Consommateur : usage résumé", "GET", "/usage", auth="consumerToken", status=200,
        tests=["pm.test('Pas de métriques techniques', () => {",
               "  const d = pm.response.json().data;",
               "  pm.expect(d.detail_level).to.eql('summary');",
               "  pm.expect(d).to.not.have.property('latency_ms');",
               "});"]),
    req("Consommateur : historique refusé", "GET", "/usage/logs", auth="consumerToken",
        status=403, tests=[err("FORBIDDEN")]),
    req("Consommateur : documentation refusée", "GET", "/docs/openapi", auth="consumerToken",
        status=403),
    req("Consommateur : administration refusée", "GET", "/admin/stats", auth="consumerToken",
        status=403),
    req("Développeur : métriques complètes", "GET", "/usage?period=day", auth="devToken",
        status=200, tests=["pm.test('detail_level full', () => "
                           "pm.expect(pm.response.json().data.detail_level).to.eql('full'));"]),
    req("Développeur : historique", "GET", "/usage/logs?page_size=5", auth="devToken", status=200),
    req("Développeur : contrat OpenAPI", "GET", "/docs/openapi", auth="devToken", status=200,
        tests=["pm.test('Contient /ai/sentiment', () => pm.expect(Object.keys("
               "pm.response.json().data.paths)).to.include('/api/v1/ai/sentiment'));"]),
    req("Consommateur : historique de son application (admin)", "GET",
        "/usage/logs?application_id={{appId}}", auth="adminToken", status=200,
        tests=["pm.test('Aucun secret dans les journaux', () => {",
               "  const t = pm.response.text();",
               "  pm.expect(t).to.not.include(pm.collectionVariables.get('apiKey'));",
               "  pm.expect(t).to.not.include(pm.collectionVariables.get('consumerToken'));",
               "  pm.expect(t).to.not.include('Postman-Passw0rd');",
               "});",
               "pm.test('Les refus 429 sont tracés', () => {",
               "  const codes = pm.response.json().data.items.map(i => i.error_code);",
               "  pm.expect(codes).to.include('QUOTA_EXCEEDED');",
               "});"]),
]})

# ------------------------------------------------------------------ 6. Révocations
folders.append({"name": "6. Révocation & suspension", "item": [
    req("Révoquer la clé", "DELETE", "/keys/{{keyId}}", auth="consumerToken", status=204),
    req("Appel avec clé révoquée", "POST", "/ai/sentiment", api_key="apiKey", status=401,
        body={"text": "Encore là ?"}, tests=[err("API_KEY_REVOKED")]),
    req("Admin : suspendre le consommateur", "PATCH", "/admin/users/{{consumerId}}/status",
        auth="adminToken", status=200, body={"is_active": False, "reason": "Test Postman"}),
    req("Consommateur suspendu : JWT refusé immédiatement", "GET", "/auth/me",
        auth="consumerToken", status=401, tests=[err("TOKEN_REVOKED")]),
    req("Consommateur suspendu : connexion refusée", "POST", "/auth/login", status=403,
        body={"email": "conso-{{runId}}@demo.io", "password": PWD},
        tests=[err("ACCOUNT_DISABLED")]),
    req("Admin : réactiver le consommateur", "PATCH", "/admin/users/{{consumerId}}/status",
        auth="adminToken", status=200, body={"is_active": True}),
    req("Déconnexion développeur", "POST", "/auth/logout", auth="devToken", status=204,
        body={"refresh_token": "{{devRefresh}}"}),
    req("Refresh après déconnexion", "POST", "/auth/refresh", status=401,
        body={"refresh_token": "{{devRefresh}}"}),
]})

collection = {
    "info": {
        "name": "API Security Platform — Projet 05",
        "description": "Scénario complet : authentification, clés API, service IA, quotas (429), "
                       "RBAC, accès horizontal/vertical, révocations. Chaque requête vérifie le "
                       "code HTTP, le format JSON unifié et les en-têtes de sécurité.",
        "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
    },
    "variable": [{"key": k, "value": ""} for k in (
        "runId", "consumerId", "consumerToken", "consumerRefresh", "devToken", "devRefresh",
        "oldDevRefresh", "adminToken", "appId", "apiKey", "keyId")],
    "item": folders,
}

environment = {
    "name": "API Security Platform — local",
    "values": [
        {"key": "baseUrl", "value": "http://localhost:8000/api/v1", "enabled": True},
        # Jamais de secret dans le dépôt : à renseigner localement (ou --env-var)
        {"key": "adminEmail", "value": "", "enabled": True},
        {"key": "adminPassword", "value": "", "type": "secret", "enabled": True},
    ],
}

(HERE / "API_Security_Platform.postman_collection.json").write_text(
    json.dumps(collection, indent=2, ensure_ascii=False), encoding="utf-8")
(HERE / "local.postman_environment.json").write_text(
    json.dumps(environment, indent=2, ensure_ascii=False), encoding="utf-8")
n = sum(len(f["item"]) for f in folders)
print(f"Collection générée : {n} requêtes dans {len(folders)} dossiers")
