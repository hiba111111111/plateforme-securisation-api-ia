# Modèle de menace simplifié (STRIDE)

*Mini-projet 05 — Plateforme de gestion et de sécurisation des APIs intelligentes.*

Méthode : on identifie les **actifs** à protéger, les **acteurs** hostiles et les
**frontières de confiance** ; on applique STRIDE à chaque flux traversant une frontière ;
pour chaque menace on indique la **contre-mesure implémentée** et le **test qui la prouve**.
Ce qui n'est pas couvert figure en §6 (risques résiduels).

## 1. Actifs

| # | Actif | Pourquoi il compte | Où il vit |
|---|---|---|---|
| A1 | Mots de passe | accès complet au compte | jamais stockés : empreinte **Argon2id** |
| A2 | Clés API | accès au service IA, consommation facturée au propriétaire | jamais stockées : empreinte **HMAC-SHA256 + pepper** ; seul le préfixe est en clair |
| A3 | JWT d'accès / refresh tokens | session de l'utilisateur | JWT : mémoire du client (15 min) ; refresh : empreinte HMAC en base (7 j) |
| A4 | `JWT_SECRET_KEY`, `API_KEY_PEPPER` | permettraient de forger des jetons / de tester des clés hors ligne | `.env` (hors Git), refus de démarrer si < 32 caractères |
| A5 | Rôles et quotas | frontière entre consommateur, développeur et admin ; maîtrise des coûts | base de données |
| A6 | Le modèle IA (temps CPU) | ressource coûteuse et lente (~70 ms/appel, sérialisé) | processus API |
| A7 | Journaux d'usage | traçabilité, preuve ; contiennent l'IP (donnée personnelle) | table `usage_logs`, 90 jours |
| A8 | Textes soumis au modèle | peuvent contenir des données personnelles | **jamais stockés ni journalisés** |

## 2. Acteurs hostiles

| Acteur | Capacités supposées |
|---|---|
| **Attaquant anonyme** | envoie des requêtes arbitraires depuis Internet, automatise (listes de mots de passe, rafales) |
| **Consommateur malveillant** | possède un compte et une clé valides ; tente d'accéder aux ressources d'autrui ou de dépasser son quota |
| **Détenteur d'un secret volé** | a récupéré une clé API, un JWT ou un refresh token (fuite dans un dépôt, poste compromis) |
| **Lecteur de la base** | a obtenu une copie de la base (sauvegarde volée, injection) mais pas le `.env` |
| **Administrateur négligent** | erreur de manipulation (se suspendre soi-même, quota incohérent) |

## 3. Frontières de confiance et flux

```mermaid
flowchart LR
    subgraph Internet["Zone non fiable — Internet"]
        U["Navigateur<br/>(utilisateur)"]
        C["Application cliente<br/>(détient une clé API)"]
        X["Attaquant"]
    end
    subgraph Serveur["Zone de confiance — serveur"]
        P["Portail Streamlit"]
        G["Passerelle<br/>(middleware + dépendances)"]
        API["Services métier"]
        M["Modèle DistilBERT"]
        DB[("Base de données")]
        ENV[/".env<br/>secrets"/]
    end
    U -- "F1 HTTPS : identifiants, JWT" --> P
    P -- "F2 HTTP : JWT" --> G
    C -- "F3 HTTPS : X-API-Key + texte" --> G
    X -. "F1 / F3 hostiles" .-> G
    G --> API
    API -- "F4 texte (jamais journalisé)" --> M
    API -- "F5 empreintes, journaux" --> DB
    ENV -. "lu au démarrage" .-> API
```

| Frontière | Flux | Contrôles appliqués à la traversée |
|---|---|---|
| **FT1** Internet → passerelle | F1, F3 | TLS (déploiement), limite de corps 413, limite par IP sur l'authentification, authentification JWT ou clé API, quotas, validation Pydantic stricte |
| **FT2** Portail → API | F2 | le portail n'a **aucun privilège propre** : il relaie le JWT de l'utilisateur ; toutes les décisions sont prises par l'API |
| **FT3** API → base | F5 | ORM paramétré, aucune donnée secrète en clair, clés étrangères et contraintes `CHECK` |
| **FT4** API → modèle | F4 | texte validé (1–2 000 caractères), tronqué à 512 tokens, **quota vérifié avant** l'inférence |

## 4. Analyse STRIDE

Légende des tests : fichiers `backend/tests/test_step*.py` ; « audit » = `load_tests/audit_secrets.py`.

### S — Usurpation d'identité (Spoofing)

| Menace | Contre-mesure | Preuve |
|---|---|---|
| Force brute / bourrage d'identifiants sur `/auth/login` | Argon2id (lent par conception) ; **verrouillage après 5 échecs pendant 15 min** (429 `ACCOUNT_LOCKED` + `Retry-After`) ; **20 requêtes/min/IP** sur login, register, refresh | `test_account_locked_after_max_failed_attempts`, `test_login_rate_limited_per_ip` |
| Énumération des comptes par la connexion | même réponse 401 `INVALID_CREDENTIALS` pour e-mail inconnu et mauvais mot de passe ; **empreinte factice** vérifiée pour un e-mail inconnu (temps de réponse identique) | `test_login_wrong_password_and_unknown_email_same_response` |
| JWT forgé, modifié ou `alg: none` | HS256 imposé (liste blanche d'algorithmes), signature, `iss`, `exp`, `type=access` et `jti` obligatoires | `test_tampered_jwt_rejected`, `test_alg_none_jwt_rejected`, `test_expired_jwt_rejected` |
| Refresh token utilisé comme jeton d'accès | jetons opaques distincts du JWT, claim `type` vérifié | `test_refresh_token_cannot_be_used_as_access_token` |
| Vol et rejeu d'un refresh token | **rotation à chaque usage** ; la réutilisation d'un jeton déjà consommé **révoque toute la famille** (le voleur et la victime sont déconnectés, la victime se reconnecte) | `test_refresh_token_reuse_revokes_whole_family` |
| Vol d'une clé API | clé affichée **une seule fois**, expiration optionnelle (≤ 365 j), **révocation immédiate**, application ou propriétaire suspendus → clé refusée | `test_revoked_key_rejected_immediately`, `test_authenticate_expired_key`, `test_authenticate_suspended_app_or_owner` |
| Devinette d'une clé API | 256 bits d'aléa (`secrets.token_urlsafe(32)`) ; comparaison en temps constant (`hmac.compare_digest`) | `test_keys_are_unique_and_random`, `test_authenticate_correct_prefix_wrong_secret` |

### T — Altération (Tampering)

| Menace | Contre-mesure | Preuve |
|---|---|---|
| S'inscrire en tant qu'admin | le schéma n'accepte que `consumer` ou `developer` | `test_register_admin_role_forbidden` |
| Affectation de masse (choisir son plan, ajouter des champs) | schémas Pydantic `extra="forbid"` ; le plan est fixé à `free` côté serveur | `test_user_cannot_choose_plan` |
| Augmenter son propre quota | `PUT /quotas/{id}` exige `quota:update` (admin) | `test_non_admin_cannot_update_quota` |
| Quota incohérent (minute > heure) | validateur Pydantic **et** contraintes `CHECK` en base | `test_quota_validation`, `test_quota_constraints_reject_incoherent_limits` |
| Injection SQL | requêtes exclusivement via SQLAlchemy (paramétrées), entrées validées par Pydantic | `test_sql_injection_attempts_are_inert`, `test_user_search_escapes_sql_wildcards` |
| Modification d'un JWT pour changer de rôle | signature ; de plus le rôle est **relu en base** à chaque requête | `test_tampered_jwt_rejected` |

### R — Répudiation

| Menace | Contre-mesure | Preuve |
|---|---|---|
| « Ce n'est pas mon application qui a fait ces appels » | chaque appel est journalisé : `request_id`, utilisateur, application, **préfixe** de clé, endpoint (gabarit de route), code, durée, IP | `test_successful_ai_call_is_logged`, `test_refusals_are_logged_with_reason` |
| Action d'administration contestée | journal d'audit `apisec.audit` (auteur, cible, action, motif) | `test_admin_actions_are_audited` |
| Corrélation client ↔ serveur | en-tête `X-Request-ID` renvoyé et journalisé | `test_security_and_timing_headers` |

### I — Divulgation d'information

| Menace | Contre-mesure | Preuve |
|---|---|---|
| Secret dans les journaux | seuls le préfixe de clé et des identifiants sont journalisés ; ni corps de requête, ni en-tête `Authorization`, ni texte analysé | 4 tests `test_no_*_in_logs` + **audit sur serveur réel : 11 secrets absents** |
| Vol de la base | mots de passe Argon2id ; clés et refresh tokens en HMAC avec un **pepper hors base** : la base seule ne permet ni de les retrouver ni de les tester | `test_key_shown_once_and_stored_hashed`, `test_refresh_tokens_stored_hashed` |
| Accès horizontal (ressource d'un autre utilisateur) | contrôle de propriété dans les services ; réponse **404** (et non 403) pour ne pas révéler l'existence | `test_horizontal_access_to_other_app_returns_404`, `test_revoke_other_users_key_returns_404`, `test_usage_of_other_users_app_is_404` |
| Erreurs de validation qui renvoient l'entrée (mot de passe en écho) | les détails 422 donnent le champ et la règle, **jamais la valeur** | `test_register_validation_errors` |
| Mise en cache de jetons / clés par un proxy ou le navigateur | `Cache-Control: no-store` sur toutes les réponses | `test_security_and_timing_headers` |
| Exposition du contrat d'API en production | `/docs` et `/openapi.json` désactivés si `ENVIRONMENT=production` ; contrat servi aux seuls développeurs (`docs:read`) | `test_consumer_cannot_read_docs` |
| IP des clients (donnée personnelle) | visible uniquement par l'admin ; purge après 90 jours | `test_logs_pagination_and_ip_privacy`, `test_usage_log_retention_purge` |
| Clickjacking, détection de type | `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, HSTS en production | `test_security_and_timing_headers` |

### D — Déni de service

| Menace | Contre-mesure | Preuve |
|---|---|---|
| Saturer le modèle IA (ressource la plus coûteuse) | **quota minute / heure / jour par application**, vérifié **avant** l'inférence ; un refus coûte 16 ms contre 280 ms pour un appel servi | `test_quota_respected_then_429` ; test de charge : modèle appelé **0 fois** sur 20 refus |
| Contourner le quota en multipliant les clés | le quota est **partagé** par toutes les clés de l'application ; 5 clés actives max par application, 10 applications max par utilisateur | `test_quota_shared_by_all_keys_of_an_app`, `test_active_key_limit` |
| Corps de requête énorme | 413 au-delà de 64 Ko, avant lecture complète ; texte limité à 2 000 caractères | `test_payload_too_large`, `test_sentiment_input_validation` |
| Rafale sur l'authentification (Argon2 est coûteux) | 20 requêtes/min/IP | `test_login_rate_limited_per_ip` |
| Croissance illimitée des journaux | rétention 90 jours | `test_usage_log_retention_purge` |
| Erreurs 500 sous charge (verrou SQLite) | mode WAL, écriture de `last_used_at` limitée à 1/min, connexion rendue avant l'inférence | test de charge : **0 erreur** sur 7 300+ requêtes |

### E — Élévation de privilèges

| Menace | Contre-mesure | Preuve |
|---|---|---|
| Consommateur ou développeur appelant une route d'administration | chaque route exige une **permission explicite** (`require_permission`) ; jamais un test de rôle en dur | 22 cas : `test_admin_routes_forbidden_for_non_admin` |
| Consommateur accédant aux fonctions développeur | permissions `docs:read`, `metrics:read:own`, `logs:read:own` absentes du rôle consumer | `test_consumer_lacks_developer_permissions` |
| Garder ses anciens droits après une rétrogradation | `token_version` incrémenté : **tous les JWT existants deviennent invalides** immédiatement | `test_role_change_revokes_old_token_and_applies` |
| Se promouvoir soi-même / admin qui se suspend | `user:manage` requis ; un admin ne peut pas modifier son propre compte (409 `CANNOT_MODIFY_SELF`) | `test_self_promotion_impossible`, `test_admin_cannot_suspend_self` |
| Routes de mesure sans contrôle d'accès laissées en production | `/bench` absentes par défaut ; `BENCHMARK_MODE=true` **refusé au démarrage** en production | `test_bench_routes_absent_by_default`, `test_benchmark_mode_forbidden_in_production` |
| Faire confiance au portail pour masquer les menus | le portail adapte l'interface, mais **chaque décision est reprise par l'API** | tests de rôles appelant l'API directement |

## 5. Matrice de risques (après contre-mesures)

Vraisemblance × impact, de 1 (faible) à 3 (élevé).

| Menace principale | Vraisemblance | Impact | Risque résiduel |
|---|:-:|:-:|:-:|
| Force brute sur les comptes | 1 | 3 | Faible |
| Vol et usage d'une clé API | 2 | 2 | **Moyen** — limité par le quota et la révocation, mais la clé reste valide jusqu'à ce que le propriétaire s'en aperçoive |
| Accès horizontal / vertical | 1 | 3 | Faible |
| Fuite de secrets par les journaux | 1 | 3 | Faible |
| Déni de service du modèle | 2 | 2 | **Moyen** — quotas par application, mais pas de limite globale ni distribuée |
| Vol de la base sans le `.env` | 1 | 2 | Faible |
| Vol du `.env` | 1 | 3 | **Moyen** — permet de forger des JWT ; aucun gestionnaire de secrets |
| Énumération par l'inscription | 2 | 1 | Faible (voir §6) |

## 6. Risques résiduels assumés et recommandations

| Risque résiduel | Pourquoi il reste | Recommandation pour la production |
|---|---|---|
| **HTTP en clair en local** | prototype sur `localhost` | TLS terminé par un reverse proxy (Nginx, Caddy) ; HSTS déjà émis si `ENVIRONMENT=production` |
| Énumération des e-mails via l'inscription (409 `EMAIL_ALREADY_EXISTS`) | compromis d'ergonomie assumé ; atténué par la limite 20/min/IP | réponse identique + e-mail de confirmation |
| Compteurs de quota **en mémoire** | un redémarrage les remet à zéro ; non partagés entre processus | Redis (`INCR` + `EXPIRE`, ou script Lua atomique) |
| Pas de limite de débit sur les routes JWT hors authentification | le JWT est court (15 min) et révocable | limite par utilisateur dans la passerelle |
| Une seule clé de signature JWT, sans rotation | simplicité | en-tête `kid` + rotation périodique ; RS256 si plusieurs services vérifient les jetons |
| Secrets dans un fichier `.env` | prototype | gestionnaire de secrets (Vault, AWS/Azure Secrets Manager) |
| Pas de MFA pour l'administrateur | hors périmètre | TOTP / WebAuthn pour le rôle admin |
| Journaux d'audit dans la même base, non signés | un admin malveillant ayant accès à la base peut les effacer | export vers un SIEM en écriture seule |
| JWT non révocable individuellement avant expiration | révocation par `token_version` = toutes les sessions de l'utilisateur | liste de `jti` révoqués si nécessaire |
| Qualité du modèle (erreurs, sarcasme) | modèle « student » léger | seuil de confiance (`is_uncertain`) et limites exposées dans chaque réponse |
