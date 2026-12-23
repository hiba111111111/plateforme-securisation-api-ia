# Plateforme de gestion et de sécurisation des APIs intelligentes

**Rapport technique — Mini-projet 05**

| | |
|---|---|
| École | EMSI Rabat — 5IIR-IADATA1, 2026-2027 |
| Module | Développement avancé |
| Groupe | 13 — Berni Hiba, Azoulay Zineb, Zouhairi Omar |
| Encadrant | Pr. Yassine Rhazali |
| Soutenance | 23/12/2026 |

---

## Résumé

Les services d'intelligence artificielle exposés par API sont coûteux à exécuter et
manipulent des données parfois sensibles : sans contrôle, une clé divulguée ou un client
trop gourmand suffit à épuiser la ressource ou à exposer des données. Ce projet réalise
une **plateforme qui place une passerelle de sécurité devant un service IA** et un
**portail** pour la gérer.

La plateforme gère des comptes avec trois rôles (consommateur, développeur, administrateur)
fondés sur des **permissions explicites** ; elle délivre des **clés API** dont seule
l'empreinte est stockée, des **JWT** courts avec renouvellement par rotation, applique des
**quotas par minute, heure et jour** pour chaque application, et **journalise** chaque appel
sans jamais conserver de secret. Le service protégé est une **analyse de sentiment
multilingue** (DistilBERT).

La vérification compte **275 tests automatisés** (97 % de couverture du backend), un
audit montrant qu'**aucun des 11 secrets** manipulés n'apparaît dans les journaux ni en base,
et un test de charge mesurant le coût du contrôle d'accès : **+4,1 % sur le p95** du
service IA, soit **1 % du temps serveur**.

---

## Table des matières

1. [Introduction](#1-introduction)
2. [Analyse des besoins](#2-analyse-des-besoins)
3. [Conception](#3-conception)
4. [Sécurité](#4-sécurité)
5. [Service intelligent](#5-service-intelligent)
6. [Réalisation](#6-réalisation)
7. [Tests et validation](#7-tests-et-validation)
8. [Performance](#8-performance)
9. [Conformité au cahier des charges](#9-conformité-au-cahier-des-charges)
10. [Limites et perspectives](#10-limites-et-perspectives)
11. [Conclusion](#11-conclusion)
12. [Annexes](#12-annexes)

---

## 1. Introduction

### 1.1 Contexte

Une organisation qui expose des modèles d'IA à des applications tierces doit répondre à
trois questions : **qui** appelle le service, **combien** il a le droit de l'appeler, et
**que s'est-il passé** en cas d'incident. Les passerelles commerciales (Kong, Apigee, AWS API
Gateway) y répondent ; ce projet en construit une version complète et maîtrisée, adaptée à un
service IA dont chaque appel coûte du temps de calcul.

### 1.2 Objectifs

1. Centraliser la gestion des **consommateurs** d'API : comptes, applications, clés.
2. **Contrôler l'accès** : authentification, rôles et permissions, quotas.
3. **Tracer et superviser** : journal de chaque appel, statistiques, latences.
4. **Administrer** : suspendre, révoquer, ajuster les quotas, avec effet immédiat.
5. **Mesurer** l'impact du contrôle d'accès sur le temps de réponse.

### 1.3 Démarche

Le projet a été réalisé en **8 étapes incrémentales**, chacune validée par ses tests avant
de passer à la suivante, la suite complète étant rejouée à chaque étape (non-régression) :

| Étape | Contenu | Tests cumulés |
|---|---|---:|
| 1 | Socle : configuration, base, format de réponse unifié, matrice RBAC | 6 |
| 2 | Authentification : inscription, connexion, JWT, refresh, force brute | 35 |
| 3 | Applications et clés API | 69 |
| 4 | Passerelle, quotas, journalisation, service IA | 101 |
| 5 | Supervision et administration | 158 |
| 6 | Portail Streamlit et distinction des rôles | 173 + 16 portail |
| 7 | Vérification : charge, audit des secrets, Postman | 179 + 16 + 16 |
| 8 | Documentation et livraison | 180 + 16 + 16 |
| 9 | Corrections de la relecture et nouvelles fonctions (mot de passe, audit, suppression, session, IP réelle) | 239 + 16 + 20 |

---

## 2. Analyse des besoins

### 2.1 Acteurs

| Acteur | Besoin principal |
|---|---|
| **Consommateur** | créer une application, obtenir une clé, appeler le service, suivre son quota |
| **Développeur** | en plus : lire la documentation, analyser latences et historique pour intégrer et déboguer |
| **Administrateur sécurité** | gérer utilisateurs, rôles, clés, quotas, révocations ; superviser la plateforme |
| **Application cliente** | appeler le service IA avec sa clé (machine à machine) |

### 2.2 Besoins fonctionnels

| # | Besoin | Réalisation |
|---|---|---|
| BF1 | Création de comptes et rôles | inscription `consumer` / `developer` ; `admin` attribué par un admin uniquement |
| BF2 | Génération et révocation de clés | `POST /keys`, `DELETE /keys/{id}` ; clé affichée une fois |
| BF3 | Authentification JWT avec expiration et renouvellement | JWT 15 min + refresh 7 j à rotation |
| BF4 | Quotas par minute, heure, jour et par application | 3 fenêtres vérifiées atomiquement ; plans Free / Pro / Enterprise |
| BF5 | Journalisation sans secret | table `usage_logs` + journal d'audit admin |
| BF6 | Supervision | appels, refus par motif, latences moyenne et p95, quotas consommés, chronologie |
| BF7 | Suspension et révocation par l'admin | utilisateurs, applications, clés, sessions — effet immédiat |
| BF8 | Endpoint intelligent protégé | `POST /ai/sentiment` (DistilBERT) |
| BF9 | Portail | connexion, applications, clés, quotas, historique, bac à sable, administration |

### 2.3 Besoins non fonctionnels

| Exigence | Mise en œuvre |
|---|---|
| Hachage des mots de passe | Argon2id, réhachage si les paramètres évoluent |
| HTTPS en déploiement | HSTS émis en production ; TLS au reverse proxy |
| Moindre privilège | 14 permissions explicites, inclusion stricte des rôles |
| Protection contre la force brute | verrouillage 5 échecs / 15 min, 20 requêtes/min/IP |
| Aucun secret dans les journaux | vérifié par 4 tests et un audit sur serveur réel |
| Format de réponse unifié (Annexe A) | `{success, data, message}` / `{success: false, error: {code, message, details}}` |
| Performance mesurée | moyenne, p95, débit, montée en charge |
| Reproductibilité | versions figées, installation en une commande, `.env` généré |

---

## 3. Conception

Diagrammes détaillés : [architecture.md](architecture.md).

### 3.1 Architecture

L'API **FastAPI** est organisée en couches : un **middleware passerelle** pour les
traitements transverses (identifiant de requête, taille du corps, limite par IP, en-têtes de
sécurité, mesure des temps, journalisation), des **dépendances de sécurité** qui chaînent
authentification → permission → quota, des **routes** qui valident les entrées, des
**services** qui portent les règles métier et le contrôle de propriété, et des
**repositories** pour l'accès aux données. Le **portail Streamlit** est un client HTTP
comme un autre : il n'a aucun privilège propre et toutes les décisions sont prises par l'API.

> Figure à insérer : diagramme « Architecture en couches » de [architecture.md](architecture.md),
> exporté en PNG depuis https://mermaid.live.

### 3.2 Modèle de données

Huit tables : six tables métier (`users`, `applications`, `api_keys`, `quotas`, `refresh_tokens`,
`usage_logs`) et deux tables de sécurité : `login_failures` (échecs de connexion par couple
e-mail + IP) et `audit_logs` (actions de l'administrateur : qui, quoi, sur qui, pourquoi, quand).
Points de conception :

- **Aucun secret en clair** : `password_hash` (Argon2id), `key_hash` et `token_hash`
  (HMAC-SHA256 avec un *pepper* stocké hors base).
- La clé API a un **préfixe public** (`sk_ab12cd34`) indexé, qui permet de la retrouver en
  une requête, de l'afficher dans le portail et de la journaliser sans exposer le secret.
- `token_version` sur l'utilisateur : l'incrémenter **invalide tous ses JWT**.
- Contraintes `CHECK` sur les quotas (`0 < minute ≤ heure ≤ jour`), en plus de la validation.
- Les journaux référencent utilisateurs et applications en `ON DELETE SET NULL` : la trace
  survit à la suppression.

### 3.3 API

36 endpoints sous `/api/v1` (plus 3 routes `/bench` pour le test de charge), documentés par OpenAPI (Swagger en développement,
`GET /docs/openapi` pour les développeurs en production). Ceux exigés par la fiche :

| Fiche | Implémentation |
|---|---|
| `POST /api/v1/auth/register` | ✅ |
| `POST /api/v1/auth/login` | ✅ (+ `/refresh`, `/logout`, `/me`) |
| `POST /api/v1/keys` | ✅ |
| `DELETE /api/v1/keys/{id}` | ✅ |
| `GET /api/v1/usage` | ✅ (+ `/usage/logs`) |
| `PUT /api/v1/quotas/{app_id}` | ✅ |

Au-delà de la fiche, l'administrateur dispose d'un CRUD complet des comptes : `POST`, `GET`,
`PATCH` (nom, e-mail) et `DELETE /api/v1/admin/users/{id}`, chaque action étant tracée dans
le journal d'audit. La suppression retire les applications, clés et quotas du compte ;
l'historique d'usage et l'audit sont conservés, anonymisés.

Toutes les réponses suivent le format de l'Annexe A :

```json
{ "success": true, "data": { "label": "positive", "confidence": 0.94, "…": "…" },
  "message": "Analyse réalisée" }

{ "success": false,
  "error": { "code": "QUOTA_EXCEEDED", "message": "Quota par minute dépassé (10 appels).",
             "details": [ { "window": "minute", "limit": 10, "reset_at": "…" } ] } }
```

### 3.4 Contrôle d'accès

Le détail figure dans [matrice_roles_permissions.md](matrice_roles_permissions.md).
Deux contrôles successifs :

1. **vertical** : la route exige une permission (`require_permission`) ; absente → **403** ;
2. **horizontal** : pour les permissions `:own`, le service vérifie la propriété de la
   ressource ; sinon → **404**, pour ne pas révéler son existence.

| | Consommateur | Développeur | Admin |
|---|:-:|:-:|:-:|
| Applications, clés, résumé d'usage | ✅ | ✅ | ✅ |
| Documentation, latences p95, historique détaillé | — | ✅ | ✅ |
| Utilisateurs, quotas, plans, révocations globales | — | — | ✅ |
| **Nombre de permissions** | 5 | 8 | 14 |

### 3.5 Choix techniques

| Besoin | Choix | Raison |
|---|---|---|
| API | FastAPI 0.115 | validation Pydantic, injection de dépendances, OpenAPI |
| ORM | SQLAlchemy 2 | SQLite en dev, PostgreSQL en production (`DATABASE_URL` + pilote `psycopg`) |
| Mots de passe | Argon2id | recommandation OWASP |
| Clés, refresh tokens | HMAC-SHA256 + pepper | secrets à haute entropie : un hachage lent n'apporte rien ; le pepper rend une copie de la base inexploitable |
| Sessions | JWT HS256 court + refresh opaque rotatif | vérification rapide, révocation possible, détection de vol |
| Quotas | fenêtres fixes en mémoire | simple, déterministe, testable avec une horloge simulée |
| Modèle | DistilBERT multilingue | français et anglais, ~70 ms sur CPU |
| Portail | Streamlit 1.41 | rapide à développer en Python |

---

## 4. Sécurité

Analyse complète : [modele_menace.md](modele_menace.md) (STRIDE, 8 actifs, 5 profils
d'attaquant, 4 frontières de confiance, 36 menaces avec contre-mesure et test).

### 4.1 Authentification des utilisateurs

- Mot de passe de 10 à 128 caractères avec minuscule, majuscule et chiffre ; haché en **Argon2id**.
- **Anti-énumération** : même réponse pour un e-mail inconnu et un mauvais mot de passe ;
  une empreinte factice est vérifiée pour un e-mail inconnu afin d'égaliser le temps de réponse.
- **Force brute** : verrouillage du compte après 5 échecs pendant 15 minutes, et 20 requêtes
  par minute et par IP sur `/login`, `/register`, `/refresh`.

### 4.2 Jetons

| Jeton | Durée | Stockage serveur | Révocation |
|---|---|---|---|
| JWT d'accès (HS256) | 15 min | aucun | `token_version` : toutes les sessions d'un coup |
| Refresh token (opaque, 384 bits) | 7 j | empreinte HMAC | unitaire ; **rotation** à chaque usage |

La **réutilisation** d'un refresh token déjà consommé est le signe d'un vol : la plateforme
révoque alors tous les refresh tokens de l'utilisateur. Le JWT impose l'algorithme (le jeton
`alg: none` est refusé), l'émetteur, l'expiration et le type.

### 4.3 Clés API

Format `sk_<8 hex>_<43 caractères>` (256 bits d'aléa). La clé complète est **affichée une
seule fois** à la création, puis seule son empreinte HMAC existe. Expiration optionnelle
(1 à 365 jours), **révocation immédiate**, 5 clés actives maximum par application. Une clé
est refusée si l'application ou son propriétaire sont suspendus.

### 4.4 Quotas

Chaque application a trois limites (minute, heure, jour), **partagées par toutes ses clés**
pour empêcher le contournement par multiplication des clés. Les trois fenêtres sont
vérifiées ensemble sous verrou : un appel refusé **ne consomme rien**. Le quota est vérifié
**avant** l'inférence, et un refus renvoie `429` avec `Retry-After` et `X-RateLimit-*`.
Plans proposés (extension facultative de la fiche) :

| Plan | Minute | Heure | Jour |
|---|---:|---:|---:|
| Free | 10 | 100 | 1 000 |
| Pro | 60 | 1 000 | 10 000 |
| Enterprise | 300 | 10 000 | 100 000 |

### 4.5 Journalisation et confidentialité

Chaque appel produit une ligne : identifiant de requête, utilisateur, application, préfixe de
clé, méthode, **gabarit** de route (`/keys/{key_id}`), code HTTP, durées (totale,
passerelle, inférence), IP, code d'erreur. **Jamais** de mot de passe, de jeton, de clé
complète ni de texte analysé. L'IP n'est visible que par l'administrateur ; les journaux sont
purgés après 90 jours. Les actions d'administration sont tracées dans un journal d'audit.

### 4.6 Durcissement HTTP

`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
`Cache-Control: no-store`, HSTS en production ; corps limité à 64 Ko (413) ; CORS restreint
aux origines déclarées ; Swagger désactivé en production ; refus de démarrer si un secret
manque ou fait moins de 32 caractères ; routes de mesure `/bench` interdites en production.

---

## 5. Service intelligent

### 5.1 Modèle

`lxyuan/distilbert-base-multilingual-cased-sentiments-student` : DistilBERT multilingue
distillé pour l'analyse de sentiment, 3 classes (positif, neutre, négatif), ~540 Mo,
exécuté sur CPU avec PyTorch.

### 5.2 Intégration

- Chargement **en arrière-plan** au démarrage : l'API répond immédiatement, l'endpoint IA
  renvoie `503 AI_SERVICE_UNAVAILABLE` (avec `Retry-After: 30`) tant que le modèle n'est pas prêt.
- Entrée validée : 1 à 2 000 caractères, au moins une lettre ; tronquée à 512 tokens.
- Inférence sérialisée par un verrou ; le temps d'**attente** et le temps de **calcul** sont
  mesurés séparément et renvoyés dans `Server-Timing`.
- **Honnêteté du résultat** : chaque réponse contient le score des 3 classes, un indicateur
  `is_uncertain` (confiance < 60 %) et la liste des **limites** du modèle.

```json
{ "label": "positive", "label_fr": "positif", "confidence": 0.94, "is_uncertain": false,
  "scores": { "positive": 0.94, "neutral": 0.04, "negative": 0.02 },
  "model": "lxyuan/distilbert-base-multilingual-cased-sentiments-student",
  "inference_ms": 66.1,
  "limitations": ["Ironie, sarcasme et second degré sont souvent mal interprétés.", "…"] }
```

### 5.3 Évaluation qualitative

16 tests avec le vrai modèle : 12 réussis, **4 erreurs connues documentées** plutôt que
masquées.

| Texte | Attendu | Obtenu | Signalé incertain |
|---|---|---|:-:|
| « Terrible experience. » | négatif | positif (56 %) | ✅ |
| « Terrible experience, never buying again. » | négatif | neutre (43 %) | ✅ |
| « Le colis est arrivé mardi. » | neutre | négatif (51 %) | ✅ |
| « Bravo, encore une panne, vraiment génial... » | négatif | positif (66 %) | ❌ |

Le seuil de confiance attrape 3 erreurs sur 4 ; le sarcasme reste une limite connue,
annoncée dans chaque réponse.

---

## 6. Réalisation

### 6.1 Organisation du code

| Partie | Lignes de Python | Contenu |
|---|---:|---|
| Backend (`app`, `ai`, `schemas`, `repositories`) | ~3 500 | API, sécurité, services, modèle |
| Tests backend | ~2 200 | 255 tests (239 + 16 avec le vrai modèle) |
| Portail (vues + tests) | ~2 000 | 11 pages, 20 tests |
| Outils (`load_tests`, `postman`, `scripts`) | ~900 | charge, audit, collection, installation |

### 6.2 Portail

Le menu est construit à partir des **permissions** renvoyées par `/auth/me` : un
consommateur voit 4 pages, un développeur 6, un administrateur 10. Les jetons restent côté
serveur, dans la session Streamlit ; le navigateur ne reçoit qu'un identifiant de session
aléatoire (cookie `SameSite=Strict`, lié au navigateur), ce qui garde la connexion après F5
sans exposer de jeton. Le jeton d'accès est renouvelé automatiquement à l'expiration.

![Clé affichée une seule fois](captures/01_cle_affichee_une_fois.png)
*Figure 1 — Création d'une clé : affichée une seule fois, puis seul le préfixe reste visible.*

![Bac à sable IA](captures/02_bac_a_sable_ia.png)
*Figure 2 — Bac à sable : appel du service IA avec la clé, scores et temps passerelle / inférence.*

![Tableau de bord développeur](captures/03_tableau_de_bord_developpeur.png)
*Figure 3 — Tableau de bord du développeur : appels, refus par motif, latences p95, quotas.*

![Historique des appels](captures/04_historique_des_appels.png)
*Figure 4 — Historique : chaque appel avec son préfixe de clé, jamais la clé elle-même.*

![Vue d'ensemble administrateur](captures/05_admin_vue_ensemble.png)
*Figure 5 — Vue d'ensemble de l'administrateur.*

![Gestion des utilisateurs](captures/06_admin_utilisateurs.png)
*Figure 6 — Gestion des utilisateurs : suspension, rôle, déverrouillage, révocation des sessions.*

![Mon compte](captures/07_mon_compte.png)
*Figure 7 — Mon compte : changement du mot de passe ; toutes les sessions sont ensuite fermées.*

![Journal d'audit](captures/08_journal_audit.png)
*Figure 8 — Journal d'audit : qui a fait quoi, sur qui, pourquoi et quand (base de démonstration).*

### 6.3 Difficultés rencontrées

| Difficulté | Solution |
|---|---|
| Streamlit récent impose une version de starlette incompatible avec FastAPI | deux environnements virtuels séparés ; le portail ne parle à l'API qu'en HTTP |
| La stratégie de contrôle d'application de Windows bloque certaines DLL (pandas récent, `gevent` de Locust) | version de pandas compatible ; outil de charge réécrit en `asyncio` + `httpx` plutôt que de désactiver la protection |
| `AppTest` de Streamlit n'exécute pas `st.navigation` | logique du menu isolée dans une fonction pure testée, plus un parcours réel dans Edge (Playwright) |
| Le modèle se trompe sur certains exemples | erreurs documentées en tests `xfail` et signalées par `is_uncertain`, plutôt que des tests ajustés pour passer |
| Erreurs 500 et lenteurs sous charge | voir §8.3 : trois corrections guidées par la mesure |

---

### 6.4 Répartition du travail

Le travail est réparti en trois parties, les mêmes que celles de la présentation.

| Membre | Partie développée | Fichiers principaux |
|---|---|---|
| **Hiba Berni** | Analyse des besoins, architecture en couches, modèle de données, rôles et permissions (RBAC), plans, configuration et scripts d'installation | `app/models/`, `app/core/config.py`, `app/core/permissions.py`, `app/core/plans.py`, `scripts/` |
| **Omar Zouhairi** | Authentification (Argon2id, JWT, refresh tokens, verrouillage par e-mail + IP, mot de passe), clés API, quotas, passerelle, service IA | `app/core/security.py`, `app/core/rate_limiter.py`, `app/middleware/`, `app/services/auth_service.py`, `app/services/api_key_service.py`, `ai/` |
| **Zineb Azoulay** | Portail Streamlit (pages par rôle, session après F5), supervision et administration (journal d'audit, suppression), tests, performance, démonstration | `frontend/`, `app/services/admin_service.py`, `app/services/usage_service.py`, `tests/`, `load_tests/` |

## 7. Tests et validation

Rapport détaillé : [rapport_tests.md](rapport_tests.md).

| Campagne | Résultat |
|---|---|
| Backend : unitaires, intégration, validation, sécurité | **239 / 239** |
| Service IA avec le vrai modèle | **12 réussis + 4 limites documentées** |
| Couverture du backend | **97 %** |
| Portail contre le vrai backend | **20 / 20** |
| Parcours réel dans Microsoft Edge | réussi, 0 exception |
| Audit des secrets sur serveur réel | **11 / 11 absents** du journal et de la base |
| Collection Postman (Newman) | **54 requêtes, 203 / 203 assertions, 0 échec** |

Le plan minimal de la fiche est entièrement couvert : connexion valide/invalide et JWT
expiré ; rôles et accès horizontal (22 cas d'escalade verticale, 404 sur la ressource
d'autrui) ; clé valide, invalide, expirée, révoquée ; quota respecté puis 429 ;
réinitialisation et révocation des accès ; absence de secret dans les journaux.

---

## 8. Performance

Rapport détaillé et conditions de mesure : [rapport_performance.md](rapport_performance.md).
Méthode : requêtes protégées et non protégées **intercalées aléatoirement** sous la même
charge (10 utilisateurs, 45 s), sur deux couples d'endpoints qui ne diffèrent que par le
contrôle d'accès.

### 8.1 Impact du contrôle d'accès

| | Sans contrôle | Avec clé + quota | Écart |
|---|---:|---:|---:|
| Endpoint minimal — moyenne | 61,4 ms | 103,5 ms | +68,5 % |
| Endpoint minimal — **p95** | 151,0 ms | 209,8 ms | +39,0 % |
| **Service IA — moyenne** | 818,8 ms | 835,2 ms | **+2,0 %** |
| **Service IA — p95** | 1 090,3 ms | 1 134,9 ms | **+4,1 %** |

Sur l'endpoint minimal `/bench/ping-protected`, le contrôle d'accès coûte **4,9 ms** côté
serveur pour un utilisateur seul et **22,6 ms** sous 10 utilisateurs simultanés (contention sur
la base et le GIL). Sur l'appel IA, il coûte **8,4 ms** sous 10 utilisateurs. C'est important pour un
endpoint vide, mais **négligeable devant l'inférence** : **1 %** du temps serveur du service IA.

### 8.2 Quotas

| Rafale de 30 requêtes, quota de 10/min | Valeur |
|---|---|
| Acceptées / refusées | 10 / 20, premier refus à la 11ᵉ requête |
| Latence d'un 200 / d'un 429 | 280 ms / **16 ms** |
| `Retry-After` présent | 100 % |
| Modèle appelé pour un refus | **0 fois** |

### 8.3 Montée en charge et corrections

| Utilisateurs | Débit | Moyenne | p95 | Passerelle | Attente du modèle | Inférence | Erreurs |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 11,3 req/s | 88 ms | 140 ms | 4,9 ms | 0 ms | 66 ms | 0 |
| 5 | 11,1 req/s | 449 ms | 623 ms | 7,4 ms | 324 ms | 89 ms | 0 |
| 10 | 11,4 req/s | 863 ms | 1 096 ms | 8,8 ms | 735 ms | 86 ms | 0 |
| 20 | 10,9 req/s | 1 788 ms | 2 186 ms | 15,4 ms | 1 636 ms | 90 ms | 0 |

Le débit plafonne à **~11 req/s, fixé par l'inférence CPU sérialisée** : la latence
supplémentaire est presque entièrement de l'attente devant le modèle, pas de la passerelle.

Le premier test de charge a révélé trois défauts invisibles aux tests fonctionnels :

| Défaut | Correction | Effet |
|---|---|---|
| Erreurs 500 `database is locked` | SQLite en mode WAL ; `last_used_at` écrit au plus une fois par minute | 0 erreur sur 7 300+ requêtes |
| Connexion à la base gardée pendant l'inférence (pool épuisé) | transaction terminée avant l'inférence | passerelle 199 ms → 15 ms à 20 utilisateurs |
| Temps d'« inférence » incluant la file d'attente | mesure séparée attente / calcul | diagnostic exact (tableau ci-dessus) |

---

## 9. Conformité au cahier des charges

| Exigence de la fiche | Statut | Où |
|---|:-:|---|
| Comptes, rôles admin / développeur / consommateur, permissions explicites | ✅ | §3.4, `permissions.py` |
| Clés aléatoires, hachées, affichées une fois, révocables | ✅ | §4.3 |
| JWT avec expiration et renouvellement contrôlé | ✅ | §4.2 |
| Quotas minute / heure / jour par application | ✅ | §4.4 |
| Journalisation sans secret | ✅ | §4.5, audit §7 |
| Supervision : appels, refus, latences, quotas, clés actives | ✅ | `GET /usage`, tableau de bord |
| Suspension et révocation par l'admin | ✅ | `/admin/*` |
| Endpoints imposés (register, login, keys, usage, quotas) | ✅ | §3.3 |
| Endpoint intelligent protégé | ✅ | §5 |
| Mesure de l'impact du contrôle d'accès et des quotas | ✅ | §8 |
| Portail : connexion, applications, clés, quotas, historique, clé masquée | ✅ | §6.2 |
| Hachage, HTTPS, moindre privilège, anti force brute, pas de secret dans les journaux | ✅ (HTTPS : au déploiement) | §4 |
| Plan de tests minimal | ✅ | §7 |
| Modèle de menace simplifié | ✅ | `modele_menace.md` |
| Matrice rôles-permissions | ✅ | `matrice_roles_permissions.md` |
| API documentée, exemples Postman | ✅ | OpenAPI, `postman/` |
| Extension : quotas par plan d'abonnement | ✅ | §4.4 |
| Annexe A : format JSON, codes HTTP, tests performance moyenne et p95 | ✅ | §3.3, §8 |

---

## 10. Limites et perspectives

| Limite du prototype | Perspective |
|---|---|
| Compteurs de quota en mémoire (perdus au redémarrage, propres à un processus) | Redis, pour plusieurs workers |
| SQLite et un seul processus | PostgreSQL, plusieurs workers uvicorn |
| Débit plafonné par l'inférence CPU (~11 req/s) | service d'inférence séparé, GPU, traitement par lots, file d'attente |
| HTTP en local | reverse proxy TLS (HSTS déjà émis en production) |
| Secrets dans un fichier `.env` ; une seule clé de signature JWT | gestionnaire de secrets ; rotation des clés (`kid`) |
| Pas d'authentification forte pour l'administrateur | MFA (TOTP / WebAuthn) |
| Énumération possible des e-mails à l'inscription | e-mail de confirmation et réponse identique |
| Qualité du modèle (sarcasme, phrases courtes) | modèle plus grand (XLM-RoBERTa), calibration du seuil |
| Supervision consultée à la demande | alertes (pics de 401 / 429, réutilisation de refresh token) vers un SIEM |

---

## 11. Conclusion

La plateforme répond à l'ensemble du cahier des charges : gestion des consommateurs,
contrôle d'accès par rôles et permissions, clés et jetons dont aucun n'est stocké en clair,
quotas multi-fenêtres, journalisation sans secret, supervision, administration à effet
immédiat et un service IA réellement protégé.

Au-delà des fonctionnalités, trois enseignements se dégagent :

1. **La sécurité se prouve.** Chaque mesure du modèle de menace est rattachée à un test ;
   l'absence de secret dans les journaux est vérifiée sur un serveur réel, pas supposée.
2. **Le coût du contrôle d'accès est faible là où il compte** : 1 % du temps d'un appel IA.
   Mieux, le quota **protège** la ressource coûteuse en refusant un appel en 16 ms.
3. **La mesure révèle ce que les tests fonctionnels ne voient pas** : les trois défauts de
   concurrence corrigés n'apparaissaient qu'à partir de 10 utilisateurs simultanés.

---

## 12. Annexes

| Annexe | Fichier |
|---|---|
| A. Modèle de menace (STRIDE) | [modele_menace.md](modele_menace.md) |
| B. Matrice rôles-permissions et endpoints | [matrice_roles_permissions.md](matrice_roles_permissions.md) |
| C. Architecture et diagrammes | [architecture.md](architecture.md) |
| D. Rapport de tests | [rapport_tests.md](rapport_tests.md) |
| E. Rapport de performance | [rapport_performance.md](rapport_performance.md) |
| F. Collection Postman | `postman/API_Security_Platform.postman_collection.json` |
| G. Installation et exécution | [README.md](../README.md) |
| H. Script de démonstration | [demo.md](demo.md) |
