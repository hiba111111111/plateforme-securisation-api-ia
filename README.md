# Plateforme de gestion et de sécurisation des APIs intelligentes

Mini-projet 05 — EMSI Rabat, 5IIR-IADATA1 (2026-2027) — Groupe 13.

Portail central de gestion des consommateurs d'API et passerelle de contrôle d'accès :
comptes, rôles (RBAC), clés API, JWT, quotas, journalisation et supervision,
avec un endpoint intelligent de démonstration protégé.

## Stack
FastAPI · SQLAlchemy (SQLite en dev / PostgreSQL) · Argon2id · PyJWT · DistilBERT (transformers) · Streamlit · pytest

## Installation rapide (Windows)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1   # environnements, dépendances, .env, tests
powershell -ExecutionPolicy Bypass -File scripts\start.ps1   # lance l'API et le portail
powershell -ExecutionPolicy Bypass -File scripts\stop.ps1    # les arrête
.venv\Scripts\python scripts\verif_plateforme.py              # vérifie la plateforme lancée (41 contrôles)
```

`start.ps1` **choisit des ports libres** (API à partir de 8800, portail à partir de 8600) :
si un port est déjà pris par un autre projet, il passe au suivant, branche le portail sur
la bonne API et affiche les adresses. Il vérifie aussi que c'est bien cette API qui répond.
Ports imposés : `start.ps1 -ApiPort 9000 -PortalPort 9001` ; sans le modèle IA : `-NoAI`.

`setup.ps1` génère un `.env` avec des secrets aléatoires et affiche **une fois** le mot de
passe du compte administrateur (`admin@example.com`).

## Installation manuelle

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (Linux/Mac : source .venv/bin/activate)
pip install -r requirements.txt
python scripts/generate_env.py    # crée .env avec des secrets aléatoires
```

Générer un secret :
```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

## Lancer l'API

```bash
cd backend
uvicorn app.main:app --reload
```

- Documentation Swagger : http://localhost:8000/docs
- Santé : http://localhost:8000/api/v1/health

## Lancer le portail (Streamlit)

Le portail a son **propre environnement** (il ne communique avec l'API que par HTTP) :

```bash
python -m venv .venv-frontend
.venv-frontend\Scripts\activate
pip install -r frontend/requirements.txt
cd frontend
streamlit run app.py                     # http://localhost:8501 (depuis frontend/ pour appliquer le thème)
```

Variable `API_BASE_URL` (défaut `http://127.0.0.1:8000/api/v1`).

| Page | Consommateur | Développeur | Admin |
|---|:-:|:-:|:-:|
| Tableau de bord (appels, refus, quotas) | ✅ résumé | ✅ + latences p95, endpoints | ✅ |
| Applications & clés (clé affichée une seule fois) | ✅ | ✅ | ✅ |
| Bac à sable IA (appel avec clé API) | ✅ | ✅ | ✅ |
| Historique des appels | — | ✅ | ✅ toutes apps + IP |
| Documentation API | — | ✅ | ✅ |
| Vue d'ensemble, Utilisateurs, Applications & quotas | — | — | ✅ |

Tests du portail (backend démarré requis) :
```bash
cd frontend
pytest tests        # ADMIN_EMAIL / ADMIN_PASSWORD dans l'environnement
```

## Rôles et permissions

| Permission | Consommateur | Développeur | Admin |
|---|:-:|:-:|:-:|
| `app:create`, `app:read:own` | ✅ | ✅ | ✅ |
| `key:create:own`, `key:revoke:own` | ✅ | ✅ | ✅ |
| `usage:read:own` (résumé, quotas) | ✅ | ✅ | ✅ |
| `metrics:read:own` (latences, p95) | — | ✅ | ✅ |
| `logs:read:own` (historique détaillé) | — | ✅ | ✅ |
| `docs:read` (contrat OpenAPI) | — | ✅ | ✅ |
| `app:read:all`, `usage:read:all` | — | — | ✅ |
| `app:manage`, `quota:update` | — | — | ✅ |
| `key:revoke:all`, `user:manage` | — | — | ✅ |

En production (`ENVIRONMENT=production`), `/docs` et `/openapi.json` publics sont désactivés :
le contrat est servi par `GET /api/v1/docs/openapi` (permission `docs:read`).

## Endpoints disponibles

| Méthode | Route | Accès | Description |
|---|---|---|---|
| GET | `/api/v1/health` | public | État de l'API et de la base |
| POST | `/api/v1/auth/register` | public | Inscription (rôle `consumer` ou `developer`, jamais `admin`) |
| POST | `/api/v1/auth/login` | public | Jeton d'accès (15 min) + refresh token (7 j) |
| POST | `/api/v1/auth/refresh` | refresh token | Rotation des jetons |
| POST | `/api/v1/auth/logout` | JWT | Révoque le refresh token |
| GET | `/api/v1/auth/me` | JWT | Profil courant |
| PUT | `/api/v1/auth/password` | JWT | Changer son mot de passe (ancien + nouveau) ; toutes les sessions sont révoquées |
| POST | `/api/v1/apps` | JWT | Créer une application (plan `free` + quota par défaut) |
| GET | `/api/v1/apps` | JWT | Mes applications (`?scope=all` : admin) |
| GET | `/api/v1/apps/{id}` | JWT, propriétaire ou admin | Détail |
| DELETE | `/api/v1/apps/{id}` | JWT, propriétaire ou admin (`?reason=`, tracé) | Supprimer l'application, ses clés et son quota (journaux conservés) |
| POST | `/api/v1/keys` | JWT, propriétaire | Générer une clé — **affichée une seule fois** |
| GET | `/api/v1/keys` | JWT | Mes clés (préfixe uniquement) |
| DELETE | `/api/v1/keys/{id}` | JWT, propriétaire ou admin | Révocation immédiate |
| POST | `/api/v1/ai/sentiment` | **X-API-Key** + quota | Analyse de sentiment (DistilBERT multilingue) |
| GET | `/api/v1/ai/info` | public | Modèle, état de chargement, limites |
| GET | `/api/v1/usage` | JWT (`?scope=all` : admin) | Appels, refus, latences moy./p95, quotas consommés, clés actives (`?period=hour\|day\|week\|month`) |
| GET | `/api/v1/usage/logs` | JWT | Historique paginé (filtres `status_code`, `error_code`, `application_id`) |
| PUT | `/api/v1/quotas/{app_id}` | **admin** | Modifier le quota (minute ≤ heure ≤ jour) |
| GET | `/api/v1/admin/stats` | **admin** | Vue globale : utilisateurs, applications, clés, usage 24 h |
| GET | `/api/v1/admin/permissions` | **admin** | Matrice rôles → permissions |
| GET | `/api/v1/admin/users` | **admin** | Recherche d'utilisateurs |
| POST | `/api/v1/admin/users` | **admin** | Créer un compte (nom, e-mail, rôle) : mot de passe temporaire affiché une fois |
| GET | `/api/v1/admin/users/{id}` | **admin** | Détail d'un compte |
| PATCH | `/api/v1/admin/users/{id}` | **admin** | Modifier le nom ou l'e-mail (audité) |
| DELETE | `/api/v1/admin/users/{id}` | **admin** | Supprimer le compte et ses applications ; usage et audit conservés, anonymisés (`?reason=`) |
| PATCH | `/api/v1/admin/users/{id}/status` | **admin** | Suspendre / réactiver (coupe JWT, refresh et clés API) |
| PATCH | `/api/v1/admin/users/{id}/role` | **admin** | Changer le rôle |
| POST | `/api/v1/admin/users/{id}/unlock` | **admin** | Déverrouiller après force brute |
| POST | `/api/v1/admin/users/{id}/revoke-sessions` | **admin** | Révoquer immédiatement toutes les sessions |
| POST | `/api/v1/admin/users/{id}/reset-password` | **admin** | Mot de passe temporaire (affiché une fois), sessions révoquées, compte déverrouillé |
| GET | `/api/v1/admin/audit` | **admin** | Journal d'audit des actions d'administration (`?action=`, paginé) |
| PATCH | `/api/v1/admin/apps/{id}/status` | **admin** | Suspendre / réactiver une application |
| PATCH | `/api/v1/admin/apps/{id}/plan` | **admin** | Changer le plan (free / pro / enterprise) |
| POST | `/api/v1/admin/apps/{id}/revoke-keys` | **admin** | Révoquer toutes les clés d'une application |

### Conservation des données
Les journaux d'usage sont conservés `USAGE_LOG_RETENTION_DAYS` jours (90 par défaut) puis purgés
au démarrage et une fois par jour. Au démarrage, les compteurs de quota du jour sont recalculés
depuis ces journaux : un redémarrage ne remet pas les quotas à zéro. Ils ne contiennent ni secret ni texte analysé ; l'adresse IP n'est visible que par l'admin.

### Appeler le service IA

```bash
curl -X POST http://localhost:8000/api/v1/ai/sentiment \
  -H "X-API-Key: sk_xxxxxxxx_..." -H "Content-Type: application/json" \
  -d '{"text": "Ce service est excellent !"}'
```

Le modèle (~540 Mo) est téléchargé au premier démarrage puis mis en cache ;
l'API démarre immédiatement et l'endpoint IA répond `503` tant qu'il n'est pas prêt.
Mettre `AI_ENABLED=false` pour démarrer sans le modèle.

### Passerelle
Chaque appel sur `/api/...` passe par la passerelle, qui :
- journalise utilisateur, application, préfixe de clé, endpoint, code HTTP, durée (jamais de secret ni de texte analysé) ;
- applique les quotas minute / heure / jour par application → `429 QUOTA_EXCEEDED` + `Retry-After` ;
- limite `/auth/login`, `/auth/register`, `/auth/refresh` par adresse IP ;
- refuse les corps > 64 Ko (`413`) ;
- ajoute `X-Request-ID`, `X-RateLimit-*`, `Server-Timing` (passerelle vs inférence) et des en-têtes de sécurité.

### Format des clés API
`sk_<8 hex>_<43 caractères aléatoires>`. Seul le préfixe `sk_xxxxxxxx` est stocké en clair
(identification dans le portail et les journaux) ; la clé complète est stockée sous forme
d'empreinte HMAC-SHA256 avec un pepper serveur.

Le compte administrateur initial est créé au démarrage à partir de `ADMIN_EMAIL` / `ADMIN_PASSWORD`.

## Lancer les tests

```bash
cd backend
pytest --cov                             # rapide : le modèle IA est simulé
RUN_SLOW=1 pytest --cov                  # avec le vrai modèle DistilBERT
```

Rapport complet : [docs/rapport_tests.md](docs/rapport_tests.md).

### Test de charge (moyenne, p95, impact du contrôle d'accès)

```bash
# Terminal 1 — routes de référence /bench activées (jamais en production)
cd backend
$env:BENCHMARK_MODE="true"; uvicorn app.main:app      # PowerShell
# Terminal 2 — ADMIN_EMAIL / ADMIN_PASSWORD dans l'environnement
python load_tests/load_test.py
```
Produit [docs/rapport_performance.md](docs/rapport_performance.md) et `load_tests/results/latest.json`.

### Audit des secrets sur serveur réel

```bash
cd backend && uvicorn app.main:app > ../server.log 2>&1
python load_tests/audit_secrets.py --log server.log --db backend/apisec.db
```

### Postman

```bash
python postman/build_collection.py       # régénère la collection
npx newman run postman/API_Security_Platform.postman_collection.json \
  -e postman/local.postman_environment.json \
  --env-var adminEmail=... --env-var adminPassword=...
```

## Structure

```
backend/
  app/
    core/        configuration, base de données, format JSON, RBAC
    models/      modèles ORM (users, applications, api_keys, quotas, usage_logs, refresh_tokens)
    api/v1/      routes
    services/    logique métier
    middleware/  passerelle (journalisation, quotas)
  ai/            modèle IA de démonstration
  schemas/       validation Pydantic
  repositories/  accès aux données
  tests/
frontend/        portail Streamlit
docs/            modèle de menace, matrice rôles-permissions, rapport de tests
docs/captures/   captures du portail
postman/         collection Postman et son générateur
load_tests/      test de charge (asyncio + httpx) et audit des secrets
scripts/         installation, lancement, génération du .env, démonstration
```

## Documentation

| Document | Contenu |
|---|---|
| [docs/rapport_technique.md](docs/rapport_technique.md) | rapport complet |
| [docs/modele_menace.md](docs/modele_menace.md) | modèle de menace STRIDE |
| [docs/matrice_roles_permissions.md](docs/matrice_roles_permissions.md) | rôles, permissions, contrôle d'accès par endpoint |
| [docs/architecture.md](docs/architecture.md) | diagrammes : cas d'utilisation, couches, données, séquences |
| [docs/rapport_tests.md](docs/rapport_tests.md) | résultats des tests, couverture, audit des secrets |
| [docs/rapport_performance.md](docs/rapport_performance.md) | impact du contrôle d'accès (moyenne, p95), montée en charge |
| [docs/presentation.md](docs/presentation.md) | plan des diapositives |
| [docs/demo.md](docs/demo.md) | script de démonstration et questions probables |
| [docs/preparation_soutenance.md](docs/preparation_soutenance.md) | préparation de la soutenance : qui dit quoi, glossaire, questions du jury, checklist |
| [docs/architecture_3d.html](docs/architecture_3d.html) | architecture 3D interactive (à ouvrir dans le navigateur, fonctionne hors ligne) |
| [docs/documentation_complete.html](docs/documentation_complete.html) | documentation complète et interactive : architecture, code, base, API, écrans, chaque fichier, questions du jury (hors ligne) |

## Déploiement en HTTPS

L'application ne gère pas TLS elle-même : en production, un proxy inverse termine HTTPS et
l'API comme le portail n'écoutent que sur `127.0.0.1`. Deux exemples prêts à adapter :

- [`deploy/Caddyfile`](deploy/Caddyfile) : certificats Let's Encrypt automatiques ;
- [`deploy/nginx.conf`](deploy/nginx.conf) : avec certbot.

Réglages à prévoir dans `.env` : `ENVIRONMENT=production` (HSTS, Swagger masqué, mode benchmark
interdit), `CORS_ORIGINS=https://votre-portail`. Lancer le portail avec `PORTAL_TRUST_PROXY=1`
pour qu'il lise l'IP du visiteur transmise par le proxy, et l'API avec
`--proxy-headers --forwarded-allow-ips 127.0.0.1`.

## Sécurité
- Aucun secret dans le code : tout passe par `.env` (ignoré par Git).
- L'application refuse de démarrer si `JWT_SECRET_KEY` ou `API_KEY_PEPPER` manquent ou font moins de 32 caractères.
- Force brute : 5 échecs bloquent le couple **e-mail + adresse IP** pendant 15 min. Le vrai
  propriétaire peut encore se connecter depuis chez lui, et un e-mail inconnu répond comme un vrai
  compte. Le portail transmet l'IP réelle du navigateur ; l'API ne la croit que si l'appel porte le
  secret partagé `PORTAL_PROXY_SECRET` (créé par `scripts/generate_env.py`).
- Session du portail : les jetons restent sur le serveur Streamlit. Le navigateur ne reçoit qu'un
  identifiant aléatoire (cookie `apisec_sid`, `SameSite=Strict`, lié au navigateur) qui permet de
  rester connecté après F5 ; il est effacé à la déconnexion.
- Toutes les actions d'administration sont inscrites dans la table `audit_logs` (page
  « Journal d'audit »), dans la même transaction que l'action.
