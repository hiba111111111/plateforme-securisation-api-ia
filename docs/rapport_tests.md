# Rapport de tests — Plateforme de gestion et de sécurisation des APIs intelligentes

*Mini-projet 05 — EMSI Rabat, 5IIR-IADATA1 — Groupe 13. Résultats du 04/12/2026.*

## 1. Synthèse

| Campagne | Outil | Résultat |
|---|---|---|
| Tests unitaires, d'intégration, de validation et de sécurité (backend) | pytest | **239 / 239 réussis** |
| Tests du service IA avec le vrai modèle DistilBERT | pytest (`RUN_SLOW=1`) | **12 réussis + 4 limites connues documentées** (`xfail`) |
| Couverture de code (backend, avec le vrai modèle) | pytest-cov | **97 %** (1 876 instructions) |
| Tests du portail Streamlit contre le vrai backend | pytest + `streamlit.testing.AppTest` | **20 / 20 réussis** |
| Parcours réel dans un navigateur (Microsoft Edge) | Playwright | Réussi, 0 exception affichée |
| Test de charge (moyenne, p95, impact du contrôle d'accès) | `load_tests/load_test.py` | Voir [rapport_performance.md](rapport_performance.md) |
| Audit « aucun secret dans les journaux ni en base » sur serveur réel | `load_tests/audit_secrets.py` | **11 / 11 secrets absents** |
| Collection Postman (54 requêtes, 203 assertions) | Postman / Newman | **54 / 54 requêtes, 203 / 203 assertions, 0 échec** |

## 2. Plan minimal de tests de la fiche (section 9)

| Exigence | Tests | Fichier |
|---|---|---|
| Connexion valide / invalide et expiration du JWT | connexion valide, mauvais mot de passe = e-mail inconnu (anti-énumération), JWT expiré, falsifié, `alg: none`, refresh token utilisé comme JWT | `test_step2_auth.py` |
| Accès selon les rôles et tentative d'accès horizontal | 22 cas d'escalade verticale (11 routes admin × consommateur et développeur, corps valide) ; lecture, listage, création de clé, révocation et statistiques sur la ressource d'autrui → 404 | `test_step3_apps_keys.py`, `test_step5_admin_usage.py`, `test_step6_roles.py` |
| Clé valide, invalide, expirée et révoquée | + clé mal formée, bon préfixe avec mauvais secret, application suspendue, propriétaire suspendu | `test_step3_apps_keys.py`, `test_step4_gateway.py` |
| Quota respecté puis dépassement avec réponse 429 | 429 + `Retry-After` + `X-RateLimit-Remaining: 0` ; un refus ne consomme pas de quota et n'appelle pas le modèle ; quota par application, partagé entre ses clés ; changement de quota immédiat ; fenêtres minute / heure / jour | `test_step4_gateway.py`, `test_step5_admin_usage.py` |
| Réinitialisation et révocation des accès | déverrouillage après force brute, révocation des sessions (JWT refusé immédiatement), suspension puis réactivation, révocation de toutes les clés, rotation et réutilisation du refresh token | `test_step2_auth.py`, `test_step5_admin_usage.py` |
| Vérification qu'aucun secret n'apparaît dans les logs | 4 tests automatiques (logs applicatifs et table `usage_logs`) + audit sur serveur réel (§5) | `test_step2_auth.py`, `test_step3_apps_keys.py`, `test_step4_gateway.py` |

## 3. Tests obligatoires de l'Annexe A.5

| Catégorie | Exemples | Couverture |
|---|---|---|
| Unitaires (logique métier, prétraitement) | limiteur à fenêtres fixes avec horloge simulée, percentile, matrice RBAC, hachage, mise en forme des prédictions | `test_step4_gateway.py`, `test_step5_admin_usage.py`, `test_step6_roles.py` |
| Intégration des endpoints | chaque route via `TestClient` sur une base SQLite isolée en mémoire | tous les fichiers `test_step*.py` |
| Validation | champs manquants, formats incorrects, valeurs limites (mot de passe, nom d'application, expiration 0 / 366 jours, texte vide / 2 001 caractères, quota incohérent, champs inattendus refusés) | 7 + 4 + 3 + 7 + 4 cas paramétrés |
| Sécurité | absence de jeton, jeton invalide, rôle insuffisant, quota dépassé, force brute, limite par IP, corps trop volumineux (413) | voir §2 |
| Service IA | exemples représentatifs FR / EN, cas ambigus, sarcasme, texte tronqué au-delà de 512 tokens, modèle en chargement (503), panne du modèle (503) | `test_ai_real_model.py`, `test_step4_gateway.py` |
| Performance | moyenne, p50, **p95**, p99, débit, montée en charge | [rapport_performance.md](rapport_performance.md) |
| Non-régression | la suite complète est rejouée à chaque étape : 6 → 35 → 69 → 101 → 158 → 173 → 179 → 180 → 239 tests, sans régression | — |

## 4. Couverture de code

Mesurée sur `app/`, `ai/`, `repositories/`, `schemas/` (hors tests), avec le vrai modèle :

| Module | Couverture |
|---|---:|
| Services (auth, clés, applications, admin, usage) | 94 à 100 % |
| Routes API | 92 à 100 % |
| Passerelle (`middleware/gateway.py`) | 89 % |
| Service IA (`ai/sentiment.py`) | 88 % |
| **Total** | **97 %** |

Lignes non couvertes : principalement des branches défensives (échec d'écriture du journal,
erreur de chargement du modèle, collision de préfixe de clé 1/2³²).

## 5. Audit des secrets sur serveur réel

`load_tests/audit_secrets.py` joue un scénario complet (inscription, échec de connexion,
rotation et réutilisation de refresh token, création de clé, appels IA, 422, clé forgée,
JWT altéré, 429, révocation, suspension) puis cherche chaque secret dans le **journal
du serveur (niveau info, journaux d'accès inclus)** et dans **toutes les colonnes de toutes les tables**.

| Secret | Journal | Base |
|---|:-:|:-:|
| Mot de passe, mot de passe erroné, mot de passe admin | absent | absent |
| JWT d'accès (utilisateur, après rotation, admin) | absent | absent |
| Refresh tokens (initial et après rotation) | absent | absent |
| Clé API complète et clé forgée | absent | absent |
| Texte soumis au modèle | absent | absent |

Seules des **empreintes** (HMAC-SHA256, Argon2id) et le **préfixe public** des clés sont stockés.

## 6. Anomalies détectées par la vérification et corrigées

| # | Anomalie | Détectée par | Correction | Preuve |
|---|---|---|---|---|
| 1 | Erreurs **500 `database is locked`** sous 10 utilisateurs simultanés | test de charge | SQLite en mode WAL + délai d'attente ; `last_used_at` écrit au plus une fois par minute (une écriture de moins par appel) | 0 erreur sur 7 300+ requêtes ; test `test_last_used_at_written_at_most_once_per_minute` |
| 2 | Passerelle à **200 ms** sous 20 utilisateurs (épuisement du pool de connexions : la connexion était gardée pendant l'inférence) | test de charge (`Server-Timing`) | transaction terminée après le contrôle d'accès, avant l'inférence | passerelle 199 ms → 15 ms à 20 utilisateurs |
| 3 | Temps d'« inférence » gonflé par la file d'attente | test de charge | mesure séparée attente / calcul (`queue` et `inference` dans `Server-Timing`) | inférence pure stable 66–90 ms à toute concurrence |
| 4 | Erreurs 404 du routeur hors format JSON unifié | test étape 1 | gestionnaire sur `starlette.exceptions.HTTPException` | `test_unknown_route_returns_unified_error_format` |
| 5 | Le sélecteur « Révoquer une clé » affichait « Aucune clé active » juste après la création d'une clé | relecture des captures du parcours Edge | invite constante ; absence de clé signalée à part | nouveau parcours Edge + 16 tests du portail |

## 7. Collection Postman

`postman/API_Security_Platform.postman_collection.json` — **54 requêtes, 203 assertions**, 7 dossiers :
santé, authentification, applications et clés, service IA, quotas et administration, rôles,
révocations. Elle crée ses propres comptes, enchaîne jetons et identifiants, et vérifie pour
chaque requête le code HTTP, le format JSON unifié et les en-têtes de sécurité. Aucun secret
n'est stocké dans `local.postman_environment.json`.

**Résultat (Newman, 18/12/2026, serveur réel avec le vrai modèle) : 54 requêtes, 203 assertions, 0 échec, temps de réponse moyen 34 ms.** Si `adminEmail` ne désigne pas le compte administrateur, la collection s'arrête avec un message explicite au lieu d'échouer en cascade : un premier essai avec un compte consommateur a ainsi montré que toutes les routes d'administration lui renvoient bien 403.

Exécution (backend démarré) :

```bash
npx newman run postman/API_Security_Platform.postman_collection.json \
  -e postman/local.postman_environment.json \
  --env-var adminEmail=<email admin> --env-var adminPassword=<mot de passe admin>
```

ou dans Postman : *Import* → collection + environnement → renseigner `adminEmail` /
`adminPassword` → *Run collection*.

## 8. Limites connues

| Limite | Impact | Piste |
|---|---|---|
| Qualité du modèle DistilBERT « student » : 4 erreurs connues (ex. « Terrible experience. » → positif 56 %) | 3 des 4 sont signalées « incertaines » par le seuil de confiance (60 %) ; le sarcasme (66 %) ne l'est pas | modèle plus grand (XLM-RoBERTa), calibration du seuil |
| Compteurs de quota en mémoire | remis à zéro au redémarrage, non partagés entre processus | Redis (`INCR` + `EXPIRE`) |
| SQLite, un seul processus | débit plafonné à ~11 req/s par l'inférence CPU sérialisée | PostgreSQL, plusieurs workers, GPU |
| Locust non utilisable sur la machine de développement | la stratégie de contrôle d'application de Windows bloque les DLL de `gevent` | outil équivalent écrit en `asyncio` + `httpx` |
| `AppTest` (Streamlit 1.41) n'exécute pas `st.navigation` | le menu n'est pas testé par AppTest | logique du menu isolée et testée (`navigation.py`) + parcours réel dans Edge |

## 9. Reproduire

```bash
# Backend (rapide, modèle simulé)
cd backend && pytest --cov

# Backend avec le vrai modèle
RUN_SLOW=1 pytest --cov

# Portail (backend démarré, ADMIN_EMAIL / ADMIN_PASSWORD définis)
cd frontend && pytest tests

# Charge (backend démarré avec BENCHMARK_MODE=true)
python load_tests/load_test.py

# Audit des secrets (backend démarré, sortie redirigée dans server.log)
python load_tests/audit_secrets.py --log server.log --db backend/apisec.db
```
