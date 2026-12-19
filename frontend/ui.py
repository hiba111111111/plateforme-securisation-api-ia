"""Composants et formats partagés par les pages du portail."""
import re
from datetime import datetime

import streamlit as st

from api_client import ApiResult

ROLE_LABELS = {"admin": "Administrateur", "developer": "Développeur", "consumer": "Consommateur"}
ROLE_COLORS = {"admin": "red", "developer": "violet", "consumer": "blue"}
PLAN_COLORS = {"free": "gray", "pro": "blue", "enterprise": "violet"}
PERIOD_LABELS = {"hour": "Dernière heure", "day": "24 heures", "week": "7 jours", "month": "30 jours"}
WINDOW_LABELS = {"minute": "Minute", "hour": "Heure", "day": "Jour"}

ERROR_HINTS = {
    "API_UNREACHABLE": "Lancez le backend : `cd backend && uvicorn app.main:app`.",
    "QUOTA_EXCEEDED": "Attendez la fin de la fenêtre ou demandez un quota plus élevé à l'administrateur.",
    "API_KEY_REVOKED": "Créez une nouvelle clé dans « Applications & clés ».",
    "API_KEY_EXPIRED": "Créez une nouvelle clé dans « Applications & clés ».",
    "APPLICATION_DISABLED": "Cette application a été suspendue par un administrateur.",
    "ACCOUNT_LOCKED": "Compte temporairement verrouillé après plusieurs échecs de connexion.",
    "TOO_MANY_REQUESTS": "Trop de tentatives depuis votre adresse, patientez une minute.",
}


def role_badge(role: str) -> str:
    return f":{ROLE_COLORS.get(role, 'gray')}-background[{ROLE_LABELS.get(role, role)}]"


def plan_badge(plan: str) -> str:
    return f":{PLAN_COLORS.get(plan, 'gray')}-background[{plan.upper()}]"


def status_badge(active: bool) -> str:
    return ":green-background[Active]" if active else ":red-background[Suspendue]"


def fmt_dt(value: str | None) -> str:
    """ISO 8601 (UTC) → date locale lisible."""
    if not value:
        return "—"
    try:
        dt = datetime.fromisoformat(value)
        return dt.astimezone().strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return value


def show_error(res: ApiResult, prefix: str = "") -> None:
    msg = f"{prefix}{res.message}" if prefix else res.message
    code = f" `{res.error_code}`" if res.error_code else ""
    st.error(f"{msg}{code}", icon=":material/error:")
    if res.details:
        for d in res.details:
            if isinstance(d, dict) and "field" in d:
                st.caption(f"• **{d['field']}** : {d['issue']}")
    if retry := res.headers.get("retry-after"):
        st.caption(f"Réessayer dans {retry} s.")
    if hint := ERROR_HINTS.get(res.error_code or ""):
        st.caption(hint)


def parse_server_timing(header: str | None) -> dict[str, float]:
    """'total;dur=27.1, gateway;dur=5.2' → {'total': 27.1, 'gateway': 5.2}"""
    if not header:
        return {}
    return {k: float(v) for k, v in re.findall(r"(\w+);dur=([\d.]+)", header)}


def page_header(title: str, caption: str | None = None) -> None:
    st.title(title)
    if caption:
        st.caption(caption)


def require(permission: str) -> None:
    """Garde côté interface (le serveur vérifie de toute façon)."""
    from api_client import has_perm

    if not has_perm(permission):
        st.error("Vous n'avez pas accès à cette page.", icon=":material/lock:")
        st.stop()
