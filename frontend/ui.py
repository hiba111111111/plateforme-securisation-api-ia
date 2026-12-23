"""Composants et formats partagés par les pages du portail."""
import base64
import re
from datetime import datetime
from html import escape
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from api_client import ApiResult

ASSETS = Path(__file__).resolve().parent / "assets"


def svg_data_uri(name: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode((ASSETS / name).read_bytes()).decode()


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


PLAN_LABELS = {"free": "Free", "pro": "Pro", "enterprise": "Enterprise"}


def esc(text: str) -> str:
    """Neutralise le Markdown d'un texte saisi par un utilisateur (liens, images)."""
    return re.sub(r"([\\`*_{}\[\]()<>#+!|:~$])", r"\\\1", text or "")


def local_time(col):
    """Dates UTC de l'API -> heure locale du poste, pour les graphiques."""
    tz = datetime.now().astimezone().tzinfo
    return pd.to_datetime(col).dt.tz_convert(tz).dt.tz_localize(None)


ACTIVITY_SERIES = ["Acceptés", "Erreurs", "Refusés"]
ACTIVITY_COLORS = ["#4F46E5", "#F59E0B", "#EF4444"]


def activity_chart(timeline: list[dict]) -> None:
    """Barres empilées Acceptés / Erreurs (5xx) / Refusés (4xx), en heure locale et format 24 h."""
    df = pd.DataFrame(timeline)
    errors = df["errors"] if "errors" in df else 0
    df["Heure"] = local_time(df["bucket"])
    df["Acceptés"] = df["calls"] - df["refused"] - errors
    df["Erreurs"] = errors
    df["Refusés"] = df["refused"]
    step = df["Heure"].sort_values().diff().median()
    fmt = "%d/%m" if pd.notna(step) and step >= pd.Timedelta(days=1) else "%H:%M"
    long = df.melt(id_vars="Heure", value_vars=ACTIVITY_SERIES, var_name="Type", value_name="Appels")
    chart = alt.Chart(long).mark_bar().encode(
        x=alt.X("Heure:T", title=None, axis=alt.Axis(format=fmt, labelAngle=0)),
        y=alt.Y("Appels:Q", title="Appels", stack=True),
        color=alt.Color("Type:N", title=None, legend=alt.Legend(orient="bottom"),
                        scale=alt.Scale(domain=ACTIVITY_SERIES, range=ACTIVITY_COLORS)),
        order=alt.Order("ordre:Q"),
        tooltip=[alt.Tooltip("Heure:T", title="Heure", format="%d/%m %H:%M"), "Type:N", "Appels:Q"],
    ).transform_calculate(ordre=f"indexof({ACTIVITY_SERIES}, datum.Type)")
    st.altair_chart(chart, use_container_width=True)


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
    """En-tête de page : petit sur-titre, titre, description."""
    sub = f'<p class="ph-sub">{escape(caption)}</p>' if caption else ""
    st.markdown(f'<div class="ph"><div class="ph-eyebrow">API Security Platform</div>'
                f'<h1 class="ph-title">{escape(title)}</h1>{sub}</div>',
                unsafe_allow_html=True)


def user_card(user: dict) -> None:
    """Carte de l'utilisateur connecté (barre latérale)."""
    name = user.get("full_name") or user.get("email", "")
    initials = "".join(w[0] for w in name.split()[:2]).upper() or "?"
    role = user.get("role", "")
    st.markdown(
        f'<div class="uc"><div class="uc-av uc-{escape(role)}">{escape(initials)}</div>'
        f'<div class="uc-txt"><b>{escape(name)}</b><span>{escape(user.get("email", ""))}</span>'
        f'<em class="chip chip-{escape(role)}">{escape(ROLE_LABELS.get(role, role))}</em></div></div>',
        unsafe_allow_html=True)


def inject_css() -> None:
    """Habillage commun du portail (aucune ressource externe)."""
    st.markdown(f"<style>{_CSS}</style>", unsafe_allow_html=True)


_CSS = """
:root{--ink:#0F172A;--mut:#64748B;--line:#E2E8F0;--card:#FFFFFF;--acc:#4F46E5;--acc2:#0EA5E9;
--sh:0 1px 2px rgba(15,23,42,.04),0 6px 20px rgba(15,23,42,.06)}
html,body,[class*="css"]{font-family:"Segoe UI",Inter,system-ui,-apple-system,Roboto,sans-serif}
[data-testid="stHeader"]{background:transparent}
[data-testid="stMainBlockContainer"]{padding-top:2.2rem;padding-bottom:3rem;max-width:1280px}
h1,h2,h3{letter-spacing:-.01em;color:var(--ink)}
h3{font-weight:700!important;font-size:1.12rem!important;margin-top:.6rem!important}

/* En-tête de page */
.ph{position:relative;padding:22px 26px;margin:0 0 18px;border-radius:18px;color:#fff;overflow:hidden;
background:linear-gradient(120deg,#4F46E5 0%,#4338CA 45%,#0EA5E9 100%);box-shadow:0 10px 30px rgba(79,70,229,.25)}
.ph:after{content:"";position:absolute;right:-60px;top:-60px;width:220px;height:220px;border-radius:50%;
background:radial-gradient(circle,rgba(255,255,255,.22),rgba(255,255,255,0) 70%)}
.ph-eyebrow{font-size:.72rem;font-weight:700;letter-spacing:.14em;text-transform:uppercase;opacity:.8}
.ph-title{color:#fff!important;font-size:1.85rem!important;font-weight:800!important;margin:.15rem 0 .1rem!important;padding:0!important}
.ph-sub{margin:0;opacity:.9;max-width:760px;font-size:.98rem}

/* Indicateurs */
[data-testid="stMetric"]{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 18px 12px;box-shadow:var(--sh);
border-top:3px solid var(--acc)}
[data-testid="stMetricLabel"] p{font-size:.76rem!important;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--mut)}
[data-testid="stMetricValue"]{font-weight:800;color:var(--ink);font-size:1.5rem}
[data-testid="stMetricValue"]>div{white-space:normal!important;overflow:visible!important;text-overflow:clip!important;line-height:1.2}

/* Formulaires, onglets, volets, alertes, tableaux */
[data-testid="stForm"]{background:var(--card);border:1px solid var(--line)!important;border-radius:16px;padding:20px 22px;box-shadow:var(--sh)}
[data-testid="stExpander"] details{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--sh)}
[data-testid="stExpander"] summary{font-weight:600}
[data-testid="stTabs"] [role="tablist"]{gap:6px;border-bottom:1px solid var(--line)}
[data-testid="stTabs"] button[role="tab"]{padding:8px 16px;border-radius:10px 10px 0 0;font-weight:600}
[data-testid="stTabs"] button[role="tab"][aria-selected="true"]{background:#EEF2FF;color:var(--acc)}
[data-testid="stAlert"]{border-radius:12px}
[data-testid="stDataFrame"]{border:1px solid var(--line);border-radius:12px;overflow:hidden;box-shadow:var(--sh);background:var(--card)}
[data-testid="stVerticalBlockBorderWrapper"]>div>[data-testid="stVerticalBlock"]{gap:.75rem}
[data-testid="stCode"],pre{border-radius:12px!important}
.stTextInput input,.stNumberInput input,.stTextArea textarea,[data-baseweb="select"]>div{border-radius:10px!important}

/* Boutons */
.stButton>button,.stFormSubmitButton>button,.stDownloadButton>button,.stLinkButton>a{border-radius:10px;font-weight:600;padding:.45rem 1.05rem;transition:all .15s}
[data-testid="stBaseButton-primary"],[data-testid="stBaseButton-primaryFormSubmit"]{background:linear-gradient(120deg,#4F46E5,#4338CA);border:0;box-shadow:0 4px 14px rgba(79,70,229,.28)}
[data-testid="stBaseButton-primary"]:hover,[data-testid="stBaseButton-primaryFormSubmit"]:hover{filter:brightness(1.08);transform:translateY(-1px)}
[data-testid="stBaseButton-secondary"],[data-testid="stBaseButton-secondaryFormSubmit"]{background:#fff;border:1px solid var(--line)}
[data-testid="stBaseButton-secondary"]:hover,[data-testid="stBaseButton-secondaryFormSubmit"]:hover{border-color:var(--acc);color:var(--acc)}

/* Barre latérale */
[data-testid="stSidebar"]{background:#FFFFFF;border-right:1px solid var(--line)}
[data-testid="stSidebarHeader"]{padding-top:1.1rem}
[data-testid="stLogo"]{height:2.6rem;max-width:15rem}
[data-testid="stNavSectionHeader"]{font-size:.7rem!important;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:#94A3B8!important;margin-top:.6rem}
[data-testid="stSidebarNavLink"]{border-radius:10px;margin:1px 0;padding:.35rem .7rem}
[data-testid="stSidebarNavLink"]:hover{background:#EEF2FF}
[data-testid="stSidebarNavSeparator"]{display:none}
.uc{display:flex;gap:12px;align-items:center;padding:12px;border:1px solid var(--line);border-radius:14px;background:linear-gradient(180deg,#F8FAFF,#FFFFFF);margin:4px 0 10px}
.uc-av{flex:none;width:42px;height:42px;border-radius:12px;display:grid;place-items:center;color:#fff;font-weight:800;letter-spacing:.02em;background:#6366F1}
.uc-av.uc-admin{background:linear-gradient(135deg,#EF4444,#B91C1C)}.uc-av.uc-developer{background:linear-gradient(135deg,#8B5CF6,#6D28D9)}.uc-av.uc-consumer{background:linear-gradient(135deg,#3B82F6,#1D4ED8)}
.uc-txt{display:flex;flex-direction:column;min-width:0;line-height:1.25}.uc-txt b{font-size:.93rem;color:var(--ink)}
.uc-txt span{font-size:.78rem;color:var(--mut);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chip{display:inline-block;width:max-content;margin-top:5px;font-style:normal;font-size:.7rem;font-weight:700;padding:2px 9px;border-radius:20px;letter-spacing:.03em}
.chip-admin{background:#FEE2E2;color:#B91C1C}.chip-developer{background:#EDE9FE;color:#6D28D9}.chip-consumer{background:#DBEAFE;color:#1D4ED8}

/* Page de connexion */
.lg-hero{text-align:center;margin:1.2rem 0 1.3rem}
.lg-hero img{width:64px;height:64px;filter:drop-shadow(0 8px 18px rgba(79,70,229,.35))}
.lg-hero h1{font-size:2.1rem!important;font-weight:800!important;margin:.6rem 0 .2rem!important;padding:0!important;
background:linear-gradient(120deg,#4338CA,#0EA5E9);-webkit-background-clip:text;background-clip:text;color:transparent!important}
.lg-hero p{color:var(--mut);margin:0;font-size:1rem}
.lg-feats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:0 0 1.2rem}
.lg-feat{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;box-shadow:var(--sh);font-size:.82rem;color:var(--mut)}
.lg-feat b{display:block;color:var(--ink);font-size:.9rem;margin-bottom:2px}
.lg-feat i{font-style:normal;display:inline-grid;place-items:center;width:26px;height:26px;border-radius:8px;background:#EEF2FF;color:var(--acc);font-weight:800;margin-bottom:6px}
.lg-foot{text-align:center;color:var(--mut);font-size:.8rem;margin-top:1rem}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;vertical-align:middle}
.dot-on{background:#22C55E;box-shadow:0 0 0 3px rgba(34,197,94,.18)}.dot-off{background:#EF4444;box-shadow:0 0 0 3px rgba(239,68,68,.18)}
@media (max-width:760px){.lg-feats{grid-template-columns:1fr}.ph-title{font-size:1.45rem!important}}
"""


def require(permission: str) -> None:
    """Garde côté interface (le serveur vérifie de toute façon)."""
    from api_client import has_perm

    if not has_perm(permission):
        st.error("Vous n'avez pas accès à cette page.", icon=":material/lock:")
        st.stop()
