# Architecture et diagrammes

*Les diagrammes sont en Mermaid : ils s'affichent directement sur GitHub / GitLab et dans
VS Code. Pour le rapport ou les diapositives : coller le bloc dans https://mermaid.live
puis exporter en PNG ou SVG.*

## 1. Cas d'utilisation

```mermaid
flowchart LR
    C(["👤 Consommateur"])
    D(["👤 Développeur"])
    A(["👤 Administrateur sécurité"])
    S(["🖥️ Application cliente"])

    subgraph Plateforme
        UC1["S'inscrire / se connecter"]
        UC2["Créer une application"]
        UC3["Générer / révoquer une clé API"]
        UC4["Consulter quotas et résumé d'usage"]
        UC5["Consulter latences, p95, historique"]
        UC6["Lire la documentation de l'API"]
        UC7["Appeler le service IA"]
        UC8["Gérer utilisateurs et rôles"]
        UC9["Modifier quotas et plans"]
        UC10["Suspendre / révoquer"]
        UC11["Superviser la plateforme"]
    end

    C --> UC1 & UC2 & UC3 & UC4
    D --> UC1 & UC2 & UC3 & UC4 & UC5 & UC6
    S -- "X-API-Key" --> UC7
    A --> UC1 & UC8 & UC9 & UC10 & UC11 & UC5
```

Le développeur hérite de tous les cas du consommateur ; l'administrateur de tous les cas
(voir [matrice_roles_permissions.md](matrice_roles_permissions.md)).

## 2. Architecture en couches

```mermaid
flowchart TB
    subgraph Clients
        B["Navigateur"]
        APP["Application cliente"]
        PM["Postman / curl"]
    end
    subgraph Front["Portail — Streamlit (.venv-frontend)"]
        NAV["navigation.py<br/>pages selon les permissions"]
        VIEWS["views/*<br/>login, apps, playground, historique, admin…"]
        AC["api_client.py<br/>JWT en session, refresh automatique"]
    end
    subgraph Back["API — FastAPI (.venv)"]
        MW["Middleware passerelle<br/>X-Request-ID · 413 · limite IP · en-têtes sécurité<br/>Server-Timing · journal d'usage"]
        DEP["Dépendances de sécurité<br/>get_current_user · require_permission · require_api_key"]
        R["Routes /api/v1<br/>auth · apps · keys · usage · quotas · admin · docs · ai"]
        SV["Services<br/>auth · application · api_key · usage · admin"]
        RL["Limiteur de quotas<br/>fenêtres fixes minute/heure/jour"]
        REPO["Repositories (SQLAlchemy)"]
        AI["Service IA<br/>DistilBERT multilingue"]
    end
    DB[("SQLite (dev)<br/>PostgreSQL (prod)")]

    B --> NAV --> VIEWS --> AC
    AC -- "HTTP + Bearer JWT" --> MW
    APP -- "HTTPS + X-API-Key" --> MW
    PM --> MW
    MW --> DEP --> R --> SV
    DEP --> RL
    SV --> REPO --> DB
    R --> AI
    MW -. "écriture asynchrone (threadpool)" .-> DB
```

| Couche | Responsabilité | Ne fait jamais |
|---|---|---|
| Middleware | transverse : traçabilité, taille, limite IP, en-têtes, journalisation | décider d'une permission |
| Dépendances | authentifier (JWT ou clé), vérifier la permission, appliquer le quota | logique métier |
| Routes | valider l'entrée (Pydantic), appeler un service, formater `{success, data}` | accès direct à la base |
| Services | règles métier, contrôle de propriété (`:own`) | connaître HTTP |
| Repositories | requêtes SQL via l'ORM | règles métier |

## 3. Modèle de données

```mermaid
erDiagram
    USERS ||--o{ APPLICATIONS : possède
    USERS ||--o{ REFRESH_TOKENS : "sessions"
    APPLICATIONS ||--o{ API_KEYS : "jusqu'à 5 actives"
    APPLICATIONS ||--|| QUOTAS : "limites"
    USERS |o--o{ USAGE_LOGS : "auteur"
    APPLICATIONS |o--o{ USAGE_LOGS : "consommateur"
    USERS |o--o{ AUDIT_LOGS : "admin auteur"

    USERS {
        int id PK
        string email UK
        string full_name
        string password_hash "Argon2id"
        enum role "admin | developer | consumer"
        bool is_active
        int token_version "révocation des JWT"
        int failed_login_attempts
        datetime locked_until
        datetime last_login_at
    }
    APPLICATIONS {
        int id PK
        int owner_id FK
        string name "unique par propriétaire"
        string description
        enum plan "free | pro | enterprise"
        bool is_active
    }
    API_KEYS {
        int id PK
        int application_id FK
        string name
        string prefix UK "sk_xxxxxxxx (public)"
        string key_hash "HMAC-SHA256 + pepper"
        enum status "active | revoked"
        datetime expires_at
        datetime revoked_at
        datetime last_used_at "écrit au plus 1/min"
    }
    QUOTAS {
        int id PK
        int application_id FK, UK
        int per_minute "CHECK > 0"
        int per_hour "CHECK minute <= heure"
        int per_day "CHECK heure <= jour"
    }
    REFRESH_TOKENS {
        int id PK
        int user_id FK
        string token_hash UK "HMAC-SHA256"
        datetime expires_at
        datetime revoked_at
    }
    USAGE_LOGS {
        int id PK
        datetime timestamp
        string request_id
        int user_id FK "SET NULL"
        int application_id FK "SET NULL"
        string key_prefix
        string auth_method "jwt | api_key"
        string endpoint "gabarit de route"
        int status_code
        float duration_ms
        float gateway_ms
        float inference_ms
        string client_ip "visible admin, 90 j"
        string error_code
    }
    LOGIN_FAILURES {
        int id PK
        string email "minuscules, UK avec ip"
        string ip "UK avec email"
        int failures
        datetime locked_until "15 min après 5 échecs"
        datetime updated_at "purgé après 1 jour"
    }
    AUDIT_LOGS {
        int id PK
        datetime created_at
        int admin_id FK "SET NULL"
        string admin_email
        string action "suspend_user, reset_password…"
        string target_type "user | application"
        int target_id
        string target_label
        string reason
        string details
    }
```

Aucune colonne ne contient de secret en clair ni de texte analysé. `login_failures` limite la
force brute par couple e-mail + IP (un attaquant ne peut pas bloquer le compte d'un autre depuis
sa propre adresse) ; `audit_logs` est écrit dans la même transaction que l'action de l'admin.

## 4. Séquence : appel protégé au service IA

```mermaid
sequenceDiagram
    autonumber
    participant C as Application cliente
    participant MW as Middleware passerelle
    participant K as require_api_key
    participant Q as Limiteur de quotas
    participant DB as Base
    participant M as Modèle IA

    C->>MW: POST /ai/sentiment<br/>X-API-Key: sk_ab12cd34_…
    MW->>MW: X-Request-ID, corps ≤ 64 Ko
    MW->>K: route + dépendances
    K->>DB: clé par préfixe
    K->>K: HMAC(pepper, clé) == key_hash ? (temps constant)
    alt clé absente / invalide / révoquée / expirée
        K-->>C: 401 INVALID_API_KEY / API_KEY_REVOKED / …
    else application ou propriétaire suspendus
        K-->>C: 403 APPLICATION_DISABLED / ACCOUNT_DISABLED
    end
    K->>DB: quota de l'application (relu à chaque appel)
    K->>Q: hit(application, minute/heure/jour)
    alt une fenêtre est pleine
        Q-->>C: 429 QUOTA_EXCEEDED + Retry-After<br/>(rien n'est consommé, modèle non appelé)
    end
    K->>DB: commit — connexion rendue AVANT l'inférence
    K->>M: texte validé (1–2 000 caractères)
    M-->>K: scores (attente + calcul mesurés)
    K-->>MW: 200 {label, confidence, is_uncertain, limitations}
    MW->>DB: usage_log (préfixe, code, durées — jamais le texte)
    MW-->>C: réponse + X-RateLimit-* + Server-Timing
```

## 5. Séquence : connexion, rotation et détection de vol du refresh token

```mermaid
sequenceDiagram
    autonumber
    participant U as Utilisateur légitime
    participant X as Voleur
    participant A as /auth
    participant DB as Base

    U->>A: POST /login (e-mail, mot de passe)
    A->>DB: Argon2id.verify (empreinte factice si e-mail inconnu)
    A-->>U: JWT (15 min) + refresh R1
    Note over U,X: R1 est volé
    U->>A: POST /refresh (R1)
    A->>DB: R1 révoqué, R2 émis
    A-->>U: JWT + R2
    X->>A: POST /refresh (R1 déjà utilisé)
    A->>DB: réutilisation détectée → révoque TOUS les refresh tokens de l'utilisateur
    A-->>X: 401 INVALID_REFRESH_TOKEN
    U->>A: POST /refresh (R2)
    A-->>U: 401 → l'utilisateur se reconnecte, le voleur est éjecté
```

## 6. Cycle de vie d'une clé API

```mermaid
stateDiagram-v2
    [*] --> Active: POST /keys<br/>(clé affichée une seule fois)
    Active --> Active: appel valide<br/>(last_used_at)
    Active --> Révoquée: DELETE /keys/{id}<br/>ou révocation admin
    Active --> Expirée: expires_at dépassé
    Active --> Bloquée: application ou<br/>propriétaire suspendus
    Bloquée --> Active: réactivation admin
    Révoquée --> [*]
    Expirée --> [*]
```

## 7. Déploiement cible (production)

```mermaid
flowchart LR
    I["Internet"] -- "HTTPS 443" --> RP["Reverse proxy<br/>Nginx / Caddy<br/>TLS, HSTS"]
    RP --> W1["uvicorn worker 1"]
    RP --> W2["uvicorn worker N"]
    RP --> ST["Portail Streamlit"]
    W1 & W2 --> PG[("PostgreSQL")]
    W1 & W2 --> RD[("Redis<br/>compteurs de quota")]
    W1 & W2 --> INF["Service d'inférence<br/>(GPU, file d'attente)"]
    VA[/"Gestionnaire de secrets"/] -.-> W1 & W2
    W1 & W2 -. "journaux" .-> SIEM["SIEM"]
```

Configurations du reverse proxy fournies : [`deploy/Caddyfile`](../deploy/Caddyfile) et
[`deploy/nginx.conf`](../deploy/nginx.conf) (voir le README, « Déploiement en HTTPS »).

Écarts entre le prototype et cette cible : voir le §6 du [modèle de menace](modele_menace.md).

## 8. Choix techniques

| Besoin | Choix | Justification |
|---|---|---|
| API | **FastAPI** | validation Pydantic, injection de dépendances (idéale pour chaîner authentification → permission → quota), OpenAPI généré |
| Persistance | **SQLAlchemy 2** + SQLite (dev) | changement de base par `DATABASE_URL` (+ pilote, ex. `psycopg`) ; contraintes déclaratives |
| Mots de passe | **Argon2id** | recommandé par l'OWASP, résistant aux GPU |
| Clés et refresh tokens | **HMAC-SHA256 + pepper** | jetons à haute entropie : un hachage lent est inutile ; le pepper hors base rend une copie de la base inexploitable |
| Sessions | **JWT court + refresh opaque rotatif** | JWT vérifiable sans base ; refresh révocable et détecteur de vol |
| Révocation immédiate des JWT | **`token_version`** dans le jeton | une lecture de l'utilisateur, déjà nécessaire pour le rôle |
| Quotas | **fenêtres fixes** en mémoire | simples, déterministes, testables avec une horloge simulée ; rechargés depuis `usage_logs` au redémarrage ; Redis en production |
| Session du portail | **cookie opaque** + jetons côté serveur | la connexion survit à F5 sans qu'aucun jeton n'atteigne le navigateur ; cookie `SameSite=Strict`, lié au navigateur |
| Modèle IA | **DistilBERT multilingue** (`lxyuan/…-sentiments-student`) | français et anglais, 3 classes, ~540 Mo, ~70 ms sur CPU |
| Portail | **Streamlit** | prototypage rapide en Python ; environnement séparé (conflit de version de starlette) |
