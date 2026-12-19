"""Matrice rôles → permissions explicites (RBAC).

C'est la source de vérité unique : chaque route protégée déclare la
permission qu'elle exige, jamais un rôle directement. Le portail lit les
permissions de l'utilisateur (/auth/me) pour adapter son interface, mais
c'est TOUJOURS le serveur qui décide.

Rôles (fiche du projet, section 3) :
- Consommateur : crée une application et utilise une clé autorisée.
  → gère ses applications et ses clés, voit ses quotas et un résumé d'usage.
- Développeur : consulte la documentation et les statistiques de son application.
  → tout ce que fait le consommateur + documentation de l'API, métriques
    techniques (latences, p95, par endpoint) et historique détaillé des appels.
- Administrateur sécurité : gère utilisateurs, rôles, clés, quotas et révocations.
"""
from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    DEVELOPER = "developer"
    CONSUMER = "consumer"


class Permission(StrEnum):
    # Applications & clés (sur ses propres ressources)
    APP_CREATE = "app:create"
    APP_READ_OWN = "app:read:own"
    KEY_CREATE_OWN = "key:create:own"
    KEY_REVOKE_OWN = "key:revoke:own"
    USAGE_READ_OWN = "usage:read:own"  # résumé : appels, refus, quotas consommés

    # Développeur
    DOCS_READ = "docs:read"  # contrat OpenAPI de la plateforme
    METRICS_READ_OWN = "metrics:read:own"  # latences moy./p95, détail par endpoint
    LOGS_READ_OWN = "logs:read:own"  # historique détaillé appel par appel

    # Administration (toutes ressources)
    APP_READ_ALL = "app:read:all"
    APP_MANAGE = "app:manage"  # suspendre une application, changer son plan
    KEY_REVOKE_ALL = "key:revoke:all"
    USAGE_READ_ALL = "usage:read:all"
    QUOTA_UPDATE = "quota:update"
    USER_MANAGE = "user:manage"


_CONSUMER = frozenset(
    {
        Permission.APP_CREATE,
        Permission.APP_READ_OWN,
        Permission.KEY_CREATE_OWN,
        Permission.KEY_REVOKE_OWN,
        Permission.USAGE_READ_OWN,
    }
)

_DEVELOPER = _CONSUMER | {
    Permission.DOCS_READ,
    Permission.METRICS_READ_OWN,
    Permission.LOGS_READ_OWN,
}

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.CONSUMER: _CONSUMER,
    Role.DEVELOPER: frozenset(_DEVELOPER),
    Role.ADMIN: frozenset(Permission),  # toutes les permissions
}


def has_permission(role: Role | str, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS.get(Role(role), frozenset())


def permissions_of(role: Role | str) -> list[str]:
    return sorted(p.value for p in ROLE_PERMISSIONS.get(Role(role), frozenset()))
