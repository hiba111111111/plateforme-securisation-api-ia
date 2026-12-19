r"""Vérification de bout en bout de la plateforme en cours d'exécution.

Crée deux comptes jetables (consommateur, développeur) et teste chaque exigence
de sécurité via la vraie API. Le mot de passe admin est lu dans .env, jamais affiché.

Prérequis : plateforme lancée avec scripts\start.ps1 (adresse lue dans .run\api_url.txt).
Usage     : .venv\Scripts\python scripts\verif_plateforme.py
"""
import secrets
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
BASE = (ROOT / ".run" / "api_url.txt").read_text().strip()
env = dict(l.split("=", 1) for l in (ROOT / ".env").read_text(encoding="utf-8").splitlines()
           if "=" in l and not l.lstrip().startswith("#"))
ADMIN = (env["ADMIN_EMAIL"].strip(), env["ADMIN_PASSWORD"].strip())

c = httpx.Client(base_url=BASE, timeout=30)
results = []


def check(section, name, ok, detail=""):
    results.append((section, name, ok))
    print(f"  {'OK ' if ok else 'ÉCHEC'}  {name}" + (f"  — {detail}" if detail else ""))


def code(r):
    try:
        return (r.json().get("error") or {}).get("code")
    except Exception:
        return None


def auth_post(path, json):
    """Appel d'un endpoint d'auth en respectant la limite 20/min/IP (attend si nécessaire)."""
    while True:
        r = c.post(path, json=json)
        if r.status_code == 429 and code(r) == "TOO_MANY_REQUESTS":
            wait = int(r.headers.get("Retry-After", "10"))
            print(f"     (limite par IP atteinte, attente {wait} s — protection anti force brute)")
            time.sleep(wait + 1)
            continue
        return r


def find(d, k):
    if isinstance(d, dict):
        if k in d:
            return d[k]
        for v in d.values():
            x = find(v, k)
            if x is not None:
                return x
    return None


def login(email, pwd):
    r = auth_post("/auth/login", {"email": email, "password": pwd})
    return r, find(r.json().get("data"), "access_token"), find(r.json().get("data"), "refresh_token")


H = lambda t: {"Authorization": f"Bearer {t}"}
K = lambda k: {"X-API-Key": k}
tag = secrets.token_hex(3)
PWD = "Verif" + secrets.token_hex(6) + "A1"
C_EMAIL, D_EMAIL = f"verif.conso.{tag}@groupe13.ma", f"verif.dev.{tag}@groupe13.ma"

print(f"API : {BASE}\nComptes jetables : {C_EMAIL}, {D_EMAIL}\n")

# ---------------------------------------------------------------- 1
print("1. Inscription et mots de passe")
r = auth_post("/auth/register", {"email": f"faible.{tag}@groupe13.ma", "full_name": "Faible", "password": "abc"})
check(1, "mot de passe faible refusé", r.status_code == 422, f"{r.status_code} {code(r)}")
r = auth_post("/auth/register", {"email": f"pirate.{tag}@groupe13.ma", "full_name": "Pirate", "password": PWD, "role": "admin"})
check(1, "impossible de s'inscrire admin", r.status_code == 422, f"{r.status_code} {code(r)}")
r1 = auth_post("/auth/register", {"email": C_EMAIL, "full_name": "Verif Conso", "password": PWD, "role": "consumer"})
r2 = auth_post("/auth/register", {"email": D_EMAIL, "full_name": "Verif Dev", "password": PWD, "role": "developer"})
check(1, "inscription consommateur et développeur", r1.status_code == 201 and r2.status_code == 201, f"{r1.status_code}/{r2.status_code}")
r = auth_post("/auth/register", {"email": C_EMAIL, "full_name": "Doublon", "password": PWD})
check(1, "e-mail déjà utilisé refusé", r.status_code == 409, f"{r.status_code} {code(r)}")

# ---------------------------------------------------------------- 2
print("\n2. Connexion")
bad = auth_post("/auth/login", {"email": C_EMAIL, "password": "Mauvais123x"})
unk = auth_post("/auth/login", {"email": f"inconnu.{tag}@groupe13.ma", "password": "Mauvais123x"})
check(2, "mauvais mot de passe → 401", bad.status_code == 401, code(bad))
check(2, "e-mail inconnu : même réponse (anti-énumération)",
      unk.status_code == bad.status_code and unk.json()["error"] == bad.json()["error"])
_, tc, rc = login(C_EMAIL, PWD)
_, td, rd = login(D_EMAIL, PWD)
ra, ta, _ = login(*ADMIN)
check(2, "connexion des 3 comptes (JWT reçu)", all([tc, td, ta]), f"admin {ra.status_code}")
r = c.get("/auth/me", headers=H("abc.def.ghi"))
check(2, "JWT falsifié → 401", r.status_code == 401, code(r))
r = c.get("/auth/me")
check(2, "sans JWT → 401", r.status_code == 401, code(r))

# ---------------------------------------------------------------- 3
print("\n3. Rôles et permissions")
perm = {n: len(find(c.get("/auth/me", headers=H(t)).json()["data"], "permissions") or [])
        for n, t in [("consommateur", tc), ("développeur", td), ("admin", ta)]}
check(3, "permissions 5 / 8 / 14", list(perm.values()) == [5, 8, 14], str(perm))
r = c.get("/admin/users", headers=H(tc))
check(3, "consommateur → page admin refusée (403)", r.status_code == 403, code(r))
r = c.get("/admin/users", headers=H(td))
check(3, "développeur → page admin refusée (403)", r.status_code == 403, code(r))
r = c.get("/usage/logs", headers=H(tc))
check(3, "consommateur → historique détaillé refusé (403)", r.status_code == 403, code(r))
r = c.get("/usage/logs", headers=H(td))
check(3, "développeur → historique détaillé autorisé", r.status_code == 200)

# ---------------------------------------------------------------- 4
print("\n4. Applications et clés")
app_c = c.post("/apps", headers=H(tc), json={"name": "Verif conso"}).json()["data"]
app_id = find(app_c, "id")
r = c.get(f"/apps/{app_id}", headers=H(td))
check(4, "application d'un autre utilisateur invisible (404)", r.status_code == 404, code(r))
r = c.post("/keys", headers=H(td), json={"application_id": app_id, "name": "vol"})
check(4, "créer une clé sur l'application d'autrui refusé", r.status_code == 404, f"{r.status_code} {code(r)}")
kr = c.post("/keys", headers=H(tc), json={"application_id": app_id, "name": "verif"})
key = kr.json()["data"]["api_key"]
key_id = kr.json()["data"]["key"]["id"]
check(4, "clé créée, affichée une fois, non mise en cache", kr.status_code == 201 and "no-store" in kr.headers.get("cache-control", ""))
lst = c.get("/keys", headers=H(tc)).text
check(4, "la liste des clés ne contient jamais la clé complète", key not in lst and key[:11] in lst)

# ---------------------------------------------------------------- 5
print("\n5. Service IA et quota (plan Free : 10/min)")
r = c.post("/ai/sentiment", json={"text": "Super service"})
check(5, "sans clé → 401", r.status_code == 401, code(r))
r = c.post("/ai/sentiment", headers=K("sk_00000000_" + "x" * 43), json={"text": "Super service"})
check(5, "clé inventée → 401", r.status_code == 401, code(r))
r = c.post("/ai/sentiment", headers=K(key), json={"text": "Le service est rapide et vraiment excellent !"})
lab = find(r.json().get("data"), "label")
check(5, "clé valide → 200 et analyse", r.status_code == 200 and lab == "positive", f"{lab}, Server-Timing: {r.headers.get('server-timing')}")
r = c.post("/ai/sentiment", headers=K(key), json={"text": "!!!"})
check(5, "texte sans lettre refusé (422)", r.status_code == 422, code(r))
codes = [c.post("/ai/sentiment", headers=K(key), json={"text": "Très bien"}).status_code for _ in range(12)]
# 2 appels déjà décomptés : le 200 ci-dessus et le 422 (un appel mal formé compte aussi)
first429 = codes.index(429) if 429 in codes else -1
check(5, "quota : 10 appels décomptés, puis 429", first429 == 8 and all(x == 429 for x in codes[first429:]),
      f"2 + {codes.count(200)}×200, puis {codes.count(429)}×429")
r = c.post("/ai/sentiment", headers=K(key), json={"text": "Très bien"})
check(5, "429 avec Retry-After et X-RateLimit", r.status_code == 429 and "retry-after" in r.headers
      and any(h.lower().startswith("x-ratelimit") for h in r.headers), f"Retry-After {r.headers.get('retry-after')} s")

# ---------------------------------------------------------------- 6
print("\n6. Administration (effet immédiat)")
r = c.patch(f"/admin/apps/{app_id}/plan", headers=H(ta), json={"plan": "pro", "apply_default_quota": True})
r2 = c.post("/ai/sentiment", headers=K(key), json={"text": "Très bien"})
check(6, "passage en Pro → l'appel refusé repasse", r.status_code == 200 and r2.status_code == 200, f"{r2.status_code}, restant {r2.headers.get('x-ratelimit-remaining')}")
c.patch(f"/admin/apps/{app_id}/plan", headers=H(ta), json={"plan": "free", "apply_default_quota": True})
uid_c = find(c.get("/auth/me", headers=H(tc)).json()["data"], "id")
c.patch(f"/admin/users/{uid_c}/status", headers=H(ta), json={"is_active": False, "reason": "vérification automatique"})
r = c.post("/ai/sentiment", headers=K(key), json={"text": "Très bien"})
check(6, "compte suspendu → clé refusée (403)", r.status_code == 403, code(r))
r = c.get("/auth/me", headers=H(tc))
check(6, "compte suspendu → JWT encore valide refusé", r.status_code == 401, code(r))
r = auth_post("/auth/refresh", {"refresh_token": rc})
check(6, "compte suspendu → renouvellement refusé", r.status_code in (401, 403), f"{r.status_code} {code(r)}")
c.patch(f"/admin/users/{uid_c}/status", headers=H(ta), json={"is_active": True})
_, tc, rc = login(C_EMAIL, PWD)
c.patch(f"/admin/apps/{app_id}/status", headers=H(ta), json={"is_active": False, "reason": "vérification"})
r = c.post("/ai/sentiment", headers=K(key), json={"text": "Très bien"})
check(6, "application suspendue → clé refusée", r.status_code == 403, code(r))
c.patch(f"/admin/apps/{app_id}/status", headers=H(ta), json={"is_active": True})
r = c.delete(f"/keys/{key_id}", headers=H(tc))
r2 = c.post("/ai/sentiment", headers=K(key), json={"text": "Très bien"})
check(6, "clé révoquée par son propriétaire → 401", r.status_code == 204 and r2.status_code == 401, f"DELETE {r.status_code}, puis {r2.status_code} {code(r2)}")
r = c.patch(f"/admin/users/{find(ra.json()['data'], 'id')}/status", headers=H(ta), json={"is_active": False})
check(6, "l'admin ne peut pas se suspendre lui-même", r.status_code in (400, 403, 409, 422), f"{r.status_code} {code(r)}")

# ---------------------------------------------------------------- 7
print("\n7. Jetons de renouvellement (rotation)")
r = auth_post("/auth/refresh", {"refresh_token": rc})
new_rc = find(r.json().get("data"), "refresh_token")
check(7, "renouvellement → nouveaux jetons", r.status_code == 200 and new_rc and new_rc != rc)
r = auth_post("/auth/refresh", {"refresh_token": rc})
check(7, "réutilisation de l'ancien jeton refusée (vol détecté)", r.status_code == 401, code(r))
r = auth_post("/auth/refresh", {"refresh_token": new_rc})
check(7, "… et toute la famille de jetons révoquée", r.status_code == 401, code(r))

# ---------------------------------------------------------------- 8
print("\n8. Force brute")
for _ in range(5):
    auth_post("/auth/login", {"email": D_EMAIL, "password": "Mauvais123x"})
r, t, _ = login(D_EMAIL, PWD)
check(8, "après 5 échecs, même le bon mot de passe est refusé", r.status_code == 429 and code(r) == "ACCOUNT_LOCKED",
      f"{code(r)}, Retry-After {r.headers.get('retry-after')} s")
uid_d = find(c.get("/auth/me", headers=H(td)).json()["data"], "id")
r = c.post(f"/admin/users/{uid_d}/unlock", headers=H(ta))
r2, t, _ = login(D_EMAIL, PWD)
check(8, "déverrouillage par l'admin → connexion possible", r.status_code == 200 and r2.status_code == 200 and t)

# ---------------------------------------------------------------- 9
print("\n9. Journalisation et en-têtes")
logs = c.get("/usage/logs", headers=H(ta), params={"per_page": 100, "scope": "all", "application_id": app_id}).text
import sqlite3
db = sqlite3.connect(f"file:{ROOT / 'backend' / 'apisec.db'}?mode=ro", uri=True)
rows = db.execute("select * from usage_logs where application_id = ?", (app_id,)).fetchall()
dump = " ".join(str(v) for row in rows for v in row)
print(f"     ({len(rows)} lignes de journal pour cette application, dans l'API et en base)")
logs = logs + " " + dump
secrets_seen = [s for s in (key, PWD, tc, rc, ADMIN[1]) if s in logs]
check(9, "aucun secret (clé, mot de passe, jeton) dans les journaux", not secrets_seen)
check(9, "le préfixe de la clé est bien journalisé", key[:11] in logs)
r = c.get("/health")
need = ["x-request-id", "x-content-type-options", "x-frame-options", "referrer-policy", "server-timing"]
check(9, "en-têtes de sécurité présents", all(h in r.headers for h in need), ", ".join(h for h in need if h not in r.headers) or "tous")
r = c.post("/ai/sentiment", headers=K(key), content=b"x" * 70_000)
check(9, "corps trop gros refusé (413)", r.status_code == 413, code(r))
r = c.get("/usage", headers=H(td))
check(9, "supervision : statistiques disponibles", r.status_code == 200)

# ---------------------------------------------------------------- bilan
ok = sum(1 for *_, o in results if o)
print(f"\nBILAN : {ok} / {len(results)} vérifications réussies")
for s, n, o in results:
    if not o:
        print(f"  ÉCHEC [{s}] {n}")
sys.exit(0 if ok == len(results) else 1)
