"""Audit « aucun secret dans les journaux ni en base » sur un serveur RÉEL.

1. Joue un scénario complet (inscription, connexion, refresh, clés, appels IA,
   erreurs, quota, révocation, suspension) en mémorisant chaque secret manipulé :
   mots de passe, JWT, refresh tokens, clés API complètes, textes analysés.
2. Cherche chacun de ces secrets dans :
   - le fichier journal du serveur (sortie standard d'uvicorn redirigée) ;
   - TOUTES les colonnes texte de TOUTES les tables de la base SQLite.

    python load_tests/audit_secrets.py --log server.log --db backend/apisec.db
    (ADMIN_EMAIL / ADMIN_PASSWORD dans l'environnement)
Code de sortie 0 si aucun secret n'est trouvé, 1 sinon.
"""
import argparse
import os
import sqlite3
import sys
import time
import uuid
from pathlib import Path

import httpx


def scenario(base: str, admin_email: str, admin_password: str) -> dict[str, str]:
    secrets: dict[str, str] = {}
    run = uuid.uuid4().hex[:8]
    c = httpx.Client(base_url=base, timeout=60)
    pwd = f"Audit-Secret-{run}-Pw1"
    wrong = f"Wrong-Secret-{run}-Pw1"
    secrets["mot de passe"] = pwd
    secrets["mot de passe erroné"] = wrong
    secrets["mot de passe admin"] = admin_password

    email = f"audit-{run}@demo.io"
    c.post("/auth/register", json={"email": email, "full_name": "Audit", "password": pwd,
                                  "role": "developer"})
    c.post("/auth/login", json={"email": email, "password": wrong})  # échec journalisé
    tok = c.post("/auth/login", json={"email": email, "password": pwd}).json()["data"]
    secrets["JWT d'accès"] = tok["access_token"]
    secrets["refresh token"] = tok["refresh_token"]
    h = {"Authorization": f"Bearer {tok['access_token']}"}

    new = c.post("/auth/refresh", json={"refresh_token": tok["refresh_token"]}).json()["data"]
    secrets["refresh token (rotation)"] = new["refresh_token"]
    secrets["JWT (rotation)"] = new["access_token"]
    h = {"Authorization": f"Bearer {new['access_token']}"}
    c.post("/auth/refresh", json={"refresh_token": tok["refresh_token"]})  # réutilisation

    tok = c.post("/auth/login", json={"email": email, "password": pwd}).json()["data"]
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    app_id = c.post("/apps", json={"name": f"Audit {run}"}, headers=h).json()["data"]["id"]
    key = c.post("/keys", json={"application_id": app_id, "name": "audit"},
                 headers=h).json()["data"]
    secrets["clé API"] = key["api_key"]
    k = {"X-API-Key": key["api_key"]}

    text = f"Texte confidentiel {run} : mon numéro client est 4242, service excellent."
    secrets["texte analysé"] = text
    c.post("/ai/sentiment", json={"text": text}, headers=k)
    c.post("/ai/sentiment", json={"text": ""}, headers=k)  # 422
    forged = key["api_key"][:-4] + "XXXX"
    secrets["clé API forgée"] = forged
    c.post("/ai/sentiment", json={"text": "test"}, headers={"X-API-Key": forged})
    c.get("/auth/me", headers={"Authorization": f"Bearer {tok['access_token']}x"})

    adm = c.post("/auth/login", json={"email": admin_email, "password": admin_password}).json()
    ah = {"Authorization": f"Bearer {adm['data']['access_token']}"}
    secrets["JWT admin"] = adm["data"]["access_token"]
    c.put(f"/quotas/{app_id}", headers=ah, json={"per_minute": 1, "per_hour": 10, "per_day": 100})
    for _ in range(3):
        c.post("/ai/sentiment", json={"text": text}, headers=k)  # 429
    c.delete(f"/keys/{key['key']['id']}", headers=h)
    c.post("/ai/sentiment", json={"text": text}, headers=k)  # révoquée
    uid = c.get("/auth/me", headers=h).json()["data"]["id"]
    c.patch(f"/admin/users/{uid}/status", headers=ah, json={"is_active": False, "reason": "audit"})
    c.get("/auth/me", headers=h)
    c.patch(f"/admin/users/{uid}/status", headers=ah, json={"is_active": True})
    return secrets


def db_dump(db_path: Path) -> tuple[str, int]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    parts, rows = [], 0
    for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        for row in con.execute(f'SELECT * FROM "{table}"'):
            rows += 1
            parts.append(" ".join(str(v) for v in row))
    con.close()
    return "\n".join(parts), rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=os.getenv("API_BASE_URL", "http://localhost:8000/api/v1"))
    ap.add_argument("--log", required=True, help="fichier journal du serveur")
    ap.add_argument("--db", required=True, help="fichier SQLite")
    args = ap.parse_args()
    admin_email, admin_password = os.getenv("ADMIN_EMAIL"), os.getenv("ADMIN_PASSWORD")
    if not admin_email or not admin_password:
        sys.exit("ADMIN_EMAIL / ADMIN_PASSWORD requis dans l'environnement")

    secrets = scenario(args.base_url.rstrip("/"), admin_email, admin_password)
    time.sleep(1)  # laisse le serveur vider ses tampons de journalisation

    log_text = Path(args.log).read_text(encoding="utf-8", errors="replace")
    db_text, db_rows = db_dump(Path(args.db))
    print(f"Journal serveur : {len(log_text.splitlines())} lignes | base : {db_rows} lignes")
    print(f"{'Secret':<28} {'Journal':>8} {'Base':>8}")
    leaks = 0
    for name, value in secrets.items():
        in_log, in_db = value in log_text, value in db_text
        leaks += in_log + in_db
        print(f"{name:<28} {'FUITE' if in_log else 'absent':>8} {'FUITE' if in_db else 'absent':>8}")
    print("RÉSULTAT :", "AUCUN SECRET TROUVÉ" if leaks == 0 else f"{leaks} FUITE(S)")
    sys.exit(1 if leaks else 0)


if __name__ == "__main__":
    main()
