# Matrice rôles – permissions (RBAC)

*Source de vérité : `backend/app/core/permissions.py`. Consultable en direct par l'admin :
`GET /api/v1/admin/permissions`.*

## 1. Principes

- **Permissions explicites.** Chaque route déclare la permission qu'elle exige
  (`require_permission(Permission.X)`) ; aucune route ne teste un rôle directement.
  Ajouter un rôle revient à lui attribuer un ensemble de permissions.
- **Moindre privilège et inclusion stricte :** consommateur ⊂ développeur ⊂ administrateur
  (vérifié par `test_matrix_is_strictly_hierarchical`).
- **Deux niveaux de contrôle :**
  1. *vertical* — le rôle possède-t-il la permission ? sinon **403 `FORBIDDEN`** ;
  2. *horizontal* — la ressource appartient-elle à l'utilisateur (suffixe `:own`) ?
     sinon **404**, pour ne pas révéler son existence. Les permissions `:all` lèvent ce contrôle.
- **Décision côté serveur uniquement.** Le portail lit `permissions` dans `/auth/me` pour
  adapter ses menus, mais l'API revérifie tout.
- **Effet immédiat.** Changer le rôle ou suspendre un compte incrémente `token_version` :
  les JWT déjà émis sont refusés (401 `TOKEN_REVOKED`) dès la requête suivante.
- L'inscription ne permet que `consumer` ou `developer` ; seul un admin attribue `admin`.

## 2. Rôles

| Rôle | Description (fiche, section 3) | Cas d'usage |
|---|---|---|
| **Consommateur** | crée une application et utilise une clé autorisée | intégrer le service IA dans son produit |
| **Développeur** | consulte la documentation et les statistiques de son application | intégrer, déboguer, optimiser |
| **Administrateur sécurité** | gère utilisateurs, rôles, clés, quotas et révocations | exploiter et sécuriser la plateforme |

## 3. Matrice des permissions

| Permission | Signification | Consommateur | Développeur | Admin |
|---|---|:-:|:-:|:-:|
| `app:create` | créer une application cliente | ✅ | ✅ | ✅ |
| `app:read:own` | lire ses applications et ses clés (préfixes) | ✅ | ✅ | ✅ |
| `key:create:own` | générer une clé pour **son** application | ✅ | ✅ | ✅ |
| `key:revoke:own` | révoquer **sa** clé | ✅ | ✅ | ✅ |
| `usage:read:own` | résumé d'usage : appels, refus, quota consommé | ✅ | ✅ | ✅ |
| `docs:read` | contrat OpenAPI de la plateforme | — | ✅ | ✅ |
| `metrics:read:own` | latences moyenne / p95, détail par endpoint | — | ✅ | ✅ |
| `logs:read:own` | historique détaillé appel par appel | — | ✅ | ✅ |
| `app:read:all` | lire toutes les applications | — | — | ✅ |
| `usage:read:all` | statistiques globales, IP des clients | — | — | ✅ |
| `app:manage` | suspendre une application, changer son plan | — | — | ✅ |
| `quota:update` | modifier un quota | — | — | ✅ |
| `key:revoke:all` | révoquer n'importe quelle clé | — | — | ✅ |
| `user:manage` | suspendre, changer de rôle, déverrouiller, révoquer les sessions | — | — | ✅ |
| **Total** | | **5** | **8** | **14** |

## 4. Matrice endpoints → contrôle d'accès

Préfixe commun : `/api/v1`.

| Méthode | Route | Authentification | Permission | Contrôle de propriété |
|---|---|---|---|---|
| GET | `/health` | aucune | — | — |
| POST | `/auth/register` | aucune (20/min/IP) | — | — |
| POST | `/auth/login` | aucune (20/min/IP, verrouillage) | — | — |
| POST | `/auth/refresh` | refresh token (20/min/IP) | — | jeton lié à l'utilisateur |
| POST | `/auth/logout` | JWT | — | jeton lié à l'utilisateur |
| GET | `/auth/me` | JWT | — | soi-même |
| POST | `/apps` | JWT | `app:create` | crée pour soi |
| GET | `/apps` | JWT | `app:read:own` (`?scope=all` : `app:read:all`) | ses applications |
| GET | `/apps/{id}` | JWT | `app:read:own` / `app:read:all` | propriétaire, sinon 404 |
| POST | `/keys` | JWT | `key:create:own` | application possédée, sinon 404 |
| GET | `/keys` | JWT | `app:read:own` | ses clés |
| DELETE | `/keys/{id}` | JWT | `key:revoke:own` / `key:revoke:all` | propriétaire, sinon 404 |
| GET | `/usage` | JWT | `usage:read:own` (+ `metrics:read:own` pour le détail ; `?scope=all` : `usage:read:all`) | ses applications |
| GET | `/usage/logs` | JWT | `logs:read:own` (IP visibles avec `usage:read:all`) | ses applications |
| GET | `/docs/openapi` | JWT | `docs:read` | — |
| PUT | `/quotas/{app_id}` | JWT | `quota:update` | — |
| GET | `/admin/stats` | JWT | `usage:read:all` | — |
| GET | `/admin/permissions` | JWT | `user:manage` | — |
| GET | `/admin/users` | JWT | `user:manage` | — |
| PATCH | `/admin/users/{id}/status` | JWT | `user:manage` | pas soi-même (409) |
| PATCH | `/admin/users/{id}/role` | JWT | `user:manage` | pas soi-même (409) |
| POST | `/admin/users/{id}/unlock` | JWT | `user:manage` | — |
| POST | `/admin/users/{id}/revoke-sessions` | JWT | `user:manage` | — |
| PATCH | `/admin/apps/{id}/status` | JWT | `app:manage` | — |
| PATCH | `/admin/apps/{id}/plan` | JWT | `app:manage` | — |
| POST | `/admin/apps/{id}/revoke-keys` | JWT | `key:revoke:all` | — |
| POST | `/ai/sentiment` | **clé API** (`X-API-Key`) + **quota** | clé active, application et propriétaire actifs | quota de l'application |
| GET | `/ai/info` | aucune | — | — |

Le service IA est volontairement protégé par **clé API** et non par JWT : c'est
l'*application* qui consomme le service (machine à machine), pas l'utilisateur du portail.
Un JWT y est refusé (`test_jwt_is_not_accepted_on_api_key_endpoint`).

## 5. Portail : pages par rôle

| Page | Consommateur | Développeur | Admin |
|---|:-:|:-:|:-:|
| Tableau de bord | résumé | + latences, p95, endpoints | + toutes les applications |
| Applications & clés | ✅ | ✅ | ✅ |
| Bac à sable IA | ✅ | ✅ | ✅ |
| Mon compte (mot de passe) | ✅ | ✅ | ✅ |
| Historique des appels | — | ✅ | ✅ + IP |
| Documentation API | — | ✅ | ✅ |
| Vue d'ensemble, Utilisateurs, Applications & quotas, Journal d'audit | — | — | ✅ |

## 6. Codes de refus

| Situation | Code HTTP | `error.code` |
|---|:-:|---|
| Pas de JWT / JWT invalide / expiré | 401 | `UNAUTHORIZED` / `INVALID_TOKEN` / `TOKEN_EXPIRED` |
| JWT émis avant un changement de rôle ou une suspension | 401 | `TOKEN_REVOKED` |
| Pas de clé / clé invalide / révoquée / expirée | 401 | `API_KEY_MISSING` / `INVALID_API_KEY` / `API_KEY_REVOKED` / `API_KEY_EXPIRED` |
| Permission absente | 403 | `FORBIDDEN` |
| Compte ou application suspendus | 403 | `ACCOUNT_DISABLED` / `APPLICATION_DISABLED` |
| Ressource d'un autre utilisateur | 404 | `APPLICATION_NOT_FOUND` / `KEY_NOT_FOUND` |
| Quota dépassé | 429 | `QUOTA_EXCEEDED` (+ `Retry-After`) |
| Compte verrouillé / trop de tentatives depuis l'IP | 429 | `ACCOUNT_LOCKED` / `TOO_MANY_REQUESTS` |

## 7. Preuves

| Propriété | Tests |
|---|---|
| Matrice conforme et hiérarchique | `test_rbac_matrix`, `test_permission_matrix`, `test_matrix_is_strictly_hierarchical` |
| Escalade verticale impossible | `test_admin_routes_forbidden_for_non_admin` (11 routes × 2 rôles), `test_self_promotion_impossible` |
| Accès horizontal impossible | `test_horizontal_access_to_other_app_returns_404`, `test_cannot_create_key_for_other_users_app`, `test_revoke_other_users_key_returns_404`, `test_usage_of_other_users_app_is_404` |
| Différences consommateur / développeur | `test_consumer_lacks_developer_permissions`, `test_consumer_gets_usage_summary_only`, `test_developer_gets_full_metrics` |
| Changement de rôle immédiat | `test_role_change_revokes_old_token_and_applies` |
