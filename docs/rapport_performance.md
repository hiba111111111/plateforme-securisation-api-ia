# Rapport de performance — impact du contrôle d'accès

*Généré automatiquement par `load_tests/load_test.py` le 04/12/2026 16:04.*

## Conditions de mesure

| Paramètre | Valeur |
|---|---|
| Machine | Windows 11, 8 cœurs logiques, Python 3.12.10 |
| Serveur | uvicorn, 1 processus, base SQLite, journalisation de chaque appel |
| Modèle IA | `lxyuan/distilbert-base-multilingual-cased-sentiments-student` (CPU) |
| Concurrence (scénarios 1 et 2) | 10 utilisateurs simultanés |
| Durée par scénario | 45.0 s |
| Méthode | Requêtes protégées et non protégées **intercalées aléatoirement** (mêmes conditions de charge). Latence mesurée côté client ; détail serveur via l'en-tête `Server-Timing`. |

## 1. Coût du contrôle d'accès seul (sans IA)

Même réponse JSON ; seule différence : authentification de la clé API (HMAC-SHA256 + lecture base) et contrôle du quota.

| Endpoint | Requêtes | Moyenne | p50 | **p95** | p99 | Débit |
|---|---:|---:|---:|---:|---:|---:|
| `GET /bench/ping` (sans contrôle) | 2747 | 61.43 ms | 41.96 ms | **150.97 ms** | 465.06 ms | 61.47 req/s |
| `GET /bench/ping-protected` (clé + quota) | 2672 | 103.49 ms | 85.86 ms | **209.84 ms** | 407.83 ms | 59.79 req/s |
| **Écart** | | +68.5 % | | **+39.0 %** | | |

Temps passé dans la passerelle (mesure serveur) : moyenne **22.61 ms**, p95 **47.75 ms**.

## 2. Service IA : avec et sans contrôle d'accès

| Endpoint | Requêtes | Moyenne | p50 | **p95** | p99 | Débit | Inférence pure (moy.) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `POST /bench/sentiment` (sans contrôle) | 280 | 818.80 ms | 785.18 ms | **1090.34 ms** | 1273.34 ms | 6.2 req/s | 83.23 ms |
| `POST /ai/sentiment` (clé + quota) | 262 | 835.16 ms | 793.03 ms | **1134.91 ms** | 1377.08 ms | 5.8 req/s | 81.34 ms |
| **Écart** | | +2.0 % | | **+4.1 %** | | | |

Part de la passerelle dans le temps serveur de `/ai/sentiment` : 8.38 ms sur 812.46 ms (**1.0 %**).

## 3. Respect du quota (application Free)

| Mesure | Valeur |
|---|---|
| Quota par minute | 10 |
| Requêtes envoyées en rafale | 30 |
| Acceptées (200) | 10 |
| Refusées (429) | 20 (première à la requête n° 11) |
| Latence moyenne d'un 200 | 280.17 ms |
| Latence moyenne d'un 429 | 15.96 ms |
| `Retry-After` présent sur chaque 429 | oui |
| Modèle appelé pour une requête refusée | 0 fois |

Un appel refusé est **plus rapide** qu'un appel accepté : le quota est vérifié avant l'inférence, ce qui protège le modèle (ressource coûteuse) contre les abus.

## 4. Montée en charge de `POST /ai/sentiment`

| Utilisateurs simultanés | Requêtes | Débit | Moyenne | **p95** | Passerelle (moy.) | Attente modèle (moy.) | Inférence pure (moy.) | Erreurs |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 328 | 11.31 req/s | 88.34 ms | **140.39 ms** | 4.93 ms | 0.00 ms | 66.11 ms | 0 |
| 5 | 331 | 11.09 req/s | 448.85 ms | **623.03 ms** | 7.44 ms | 323.90 ms | 88.84 ms | 0 |
| 10 | 344 | 11.43 req/s | 863.27 ms | **1096.44 ms** | 8.84 ms | 734.64 ms | 86.04 ms | 0 |
| 20 | 338 | 10.9 req/s | 1787.95 ms | **2185.91 ms** | 15.41 ms | 1636.37 ms | 90.08 ms | 0 |

## Interprétation

- Sur l'endpoint minimal `/bench/ping-protected`, le contrôle d'accès (clé API + quota) coûte **4.93 ms** côté serveur pour un utilisateur seul, et **22.61 ms** (p95 47.75 ms) sous 10 utilisateurs simultanés : la hausse vient de la contention sur la base SQLite et le GIL, partagés par toutes les requêtes.
- Sur le service IA, ce coût est **faible devant l'inférence** : 1.0 % du temps serveur, soit un écart de p95 de +4.1 % entre version protégée et non protégée.
- Quand la concurrence augmente, la latence croît surtout parce que l'inférence CPU est **sérialisée** (un seul modèle, un seul processus) : les requêtes attendent leur tour. Le débit plafonne donc au débit du modèle, pas de la passerelle.
- Les 429 sont servis sans appeler le modèle : le quota protège la ressource coûteuse.

## Limites de la mesure

- Client et serveur sur la **même machine** : ils se partagent le CPU.
- SQLite et un seul processus uvicorn : configuration de prototype. En production : PostgreSQL, plusieurs workers, compteurs de quota dans Redis.
- Les compteurs de quota sont en mémoire (non partagés entre processus).
