"""Menu du portail selon les permissions (logique pure, testable sans Streamlit)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class PageSpec:
    section: str
    view: str  # fichier dans views/
    title: str
    icon: str
    permission: str | None = None  # None : accessible à tout utilisateur connecté
    default: bool = False


PAGES: list[PageSpec] = [
    PageSpec("Mon espace", "dashboard.py", "Tableau de bord", ":material/dashboard:", default=True),
    PageSpec("Mon espace", "applications.py", "Applications & clés", ":material/key:"),
    PageSpec("Mon espace", "playground.py", "Bac à sable IA", ":material/psychology:"),
    PageSpec("Mon espace", "account.py", "Mon compte", ":material/person:"),
    PageSpec("Développeur", "history.py", "Historique des appels", ":material/history:",
             "logs:read:own"),
    PageSpec("Développeur", "docs.py", "Documentation API", ":material/menu_book:", "docs:read"),
    PageSpec("Administration", "admin_overview.py", "Vue d'ensemble", ":material/monitoring:",
             "usage:read:all"),
    PageSpec("Administration", "admin_users.py", "Utilisateurs", ":material/group:",
             "user:manage"),
    PageSpec("Administration", "admin_apps.py", "Applications & quotas", ":material/tune:",
             "app:manage"),
    PageSpec("Administration", "admin_audit.py", "Journal d'audit", ":material/policy:",
             "user:manage"),
]


def visible_pages(permissions: list[str] | set[str]) -> dict[str, list[PageSpec]]:
    """Sections et pages visibles pour un ensemble de permissions (ordre conservé)."""
    perms = set(permissions)
    sections: dict[str, list[PageSpec]] = {}
    for page in PAGES:
        if page.permission is None or page.permission in perms:
            sections.setdefault(page.section, []).append(page)
    return sections
