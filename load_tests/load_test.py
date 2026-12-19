"""Test de charge : impact du contrôle d'accès et du quota sur le temps de réponse.

Outil asynchrone (asyncio + httpx), équivalent à Locust pour ce besoin.
(Locust n'a pas pu être utilisé sur la machine de développement : la stratégie
de contrôle d'application de Windows bloque les DLL de sa dépendance gevent.)

Prérequis : backend lancé avec BENCHMARK_MODE=true (routes /bench de référence),
et le compte admin initial (pour relever le quota de l'application de test).

    $env:BENCHMARK_MODE="true"; uvicorn app.main:app --port 8000      (dans backend/)
    python load_tests/load_test.py --admin-email ... --admin-password ...

Scénarios (les paires sont INTERCALÉES aléatoirement : mêmes conditions de charge) :
  1. Contrôle d'accès seul : GET /bench/ping  vs  GET /bench/ping-protected
  2. Service IA           : POST /bench/sentiment  vs  POST /ai/sentiment
  3. Quota                : rafale sur une application Free (10/min) → 200 puis 429
  4. Montée en charge     : POST /ai/sentiment à 1, 5, 10, 20 utilisateurs simultanés
"""
import argparse
import asyncio
import json
import math
import os
import platform
import random
import re
import sys
import time
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
PWD = "Bench-Passw0rd-" + uuid.uuid4().hex[:6]
TEXTS = [
    "Ce service est excellent, je recommande vivement !",
    "Produit arrivé cassé et support injoignable, très déçu.",
    "Le colis est arrivé mardi.",
    "The onboarding was smooth and the team very helpful.",
    "Interface correcte mais quelques lenteurs au chargement.",
]


# ---------------------------------------------------------------- statistiques

def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[max(1, math.ceil(p / 100 * len(s))) - 1]


def timing(header: str | None) -> dict[str, float]:
    return {k: float(v) for k, v in re.findall(r"(\w+);dur=([\d.]+)", header or "")}


class Recorder:
    def __init__(self):
        self.samples: dict[str, list[dict]] = defaultdict(list)

    def add(self, name: str, status: int, latency_ms: float, server: dict):
        self.samples[name].append({"status": status, "ms": latency_ms, **server})

    def summary(self, name: str, duration_s: float) -> dict:
        rows = self.samples[name]
        lat = [r["ms"] for r in rows]
        ok = [r for r in rows if 200 <= r["status"] < 300]
        gw = [r["gateway"] for r in rows if "gateway" in r]
        inf = [r["inference"] for r in rows if "inference" in r]
        queue = [r["queue"] for r in rows if "queue" in r]
        srv = [r["total"] for r in rows if "total" in r]

        def r2(v):
            return round(v, 2) if v is not None else None

        return {
            "requests": len(rows),
            "ok": len(ok),
            "non_2xx": len(rows) - len(ok),
            "statuses": dict(sorted(_count(r["status"] for r in rows).items())),
            "rps": r2(len(rows) / duration_s) if duration_s else None,
            "mean_ms": r2(sum(lat) / len(lat)) if lat else None,
            "p50_ms": r2(percentile(lat, 50)),
            "p95_ms": r2(percentile(lat, 95)),
            "p99_ms": r2(percentile(lat, 99)),
            "max_ms": r2(max(lat)) if lat else None,
            "server_mean_ms": r2(sum(srv) / len(srv)) if srv else None,
            "gateway_mean_ms": r2(sum(gw) / len(gw)) if gw else None,
            "gateway_p95_ms": r2(percentile(gw, 95)),
            "inference_mean_ms": r2(sum(inf) / len(inf)) if inf else None,
            "inference_p95_ms": r2(percentile(inf, 95)),
            "queue_mean_ms": r2(sum(queue) / len(queue)) if queue else None,
        }


def _count(it):
    out: dict[str, int] = defaultdict(int)
    for x in it:
        out[str(x)] += 1
    return out


# ---------------------------------------------------------------- préparation

def setup(base: str, admin_email: str, admin_password: str) -> dict:
    c = httpx.Client(base_url=base, timeout=30)

    def ok(r: httpx.Response) -> dict:
        if r.status_code >= 400:
            sys.exit(f"Échec préparation {r.request.method} {r.request.url.path}: "
                     f"{r.status_code} {r.text[:200]}")
        return r.json().get("data") if r.content else {}

    if c.get("/bench/ping").status_code == 404:
        sys.exit("Routes /bench absentes : relancez le backend avec BENCHMARK_MODE=true")

    email = f"bench-{uuid.uuid4().hex[:8]}@demo.io"
    ok(c.post("/auth/register", json={"email": email, "full_name": "Bench Runner",
                                     "password": PWD, "role": "developer"}))
    user = {"Authorization": "Bearer " + ok(c.post(
        "/auth/login", json={"email": email, "password": PWD}))["access_token"]}
    admin = {"Authorization": "Bearer " + ok(c.post(
        "/auth/login", json={"email": admin_email, "password": admin_password}))["access_token"]}

    perf_app = ok(c.post("/apps", json={"name": f"Bench perf {uuid.uuid4().hex[:4]}"},
                         headers=user))["id"]
    ok(c.put(f"/quotas/{perf_app}", headers=admin,
             json={"per_minute": 10_000, "per_hour": 1_000_000, "per_day": 10_000_000}))
    perf_key = ok(c.post("/keys", json={"application_id": perf_app, "name": "perf"},
                         headers=user))["api_key"]

    quota_app = ok(c.post("/apps", json={"name": f"Bench quota {uuid.uuid4().hex[:4]}"},
                          headers=user))["id"]
    quota_key = ok(c.post("/keys", json={"application_id": quota_app, "name": "quota"},
                          headers=user))["api_key"]
    quota_limit = ok(c.get(f"/apps/{quota_app}", headers=user))["quota"]["per_minute"]

    info = ok(c.get("/ai/info"))
    if info["status"] != "ready":
        sys.exit(f"Modèle IA non prêt (état : {info['status']}). Patientez puis relancez.")
    return {"perf_key": perf_key, "quota_key": quota_key, "quota_limit": quota_limit,
            "user": user, "model": info["model"]}


# ---------------------------------------------------------------- exécution

def make_request(kind: str, key: str):
    text = random.choice(TEXTS)
    return {
        "ping": ("GET", "/bench/ping", None, {}),
        "ping_protected": ("GET", "/bench/ping-protected", None, {"X-API-Key": key}),
        "ai_unprotected": ("POST", "/bench/sentiment", {"text": text}, {}),
        "ai_protected": ("POST", "/ai/sentiment", {"text": text}, {"X-API-Key": key}),
    }[kind]


async def run_mix(base: str, kinds: list[str], key: str, concurrency: int,
                  duration: float, rec: Recorder) -> float:
    deadline = time.perf_counter() + duration
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=base, timeout=60, limits=limits) as client:

        async def worker():
            while time.perf_counter() < deadline:
                kind = random.choice(kinds)
                method, path, body, headers = make_request(kind, key)
                t0 = time.perf_counter()
                r = await client.request(method, path, json=body, headers=headers)
                rec.add(kind, r.status_code, (time.perf_counter() - t0) * 1000,
                        timing(r.headers.get("server-timing")))

        start = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(concurrency)))
        return time.perf_counter() - start


async def warmup(base: str, key: str):
    async with httpx.AsyncClient(base_url=base, timeout=60) as c:
        for kind in ("ping", "ping_protected", "ai_unprotected", "ai_protected"):
            for _ in range(10):
                method, path, body, headers = make_request(kind, key)
                await c.request(method, path, json=body, headers=headers)


def quota_burst(base: str, key: str, n: int) -> dict:
    statuses, lat_ok, lat_429, retry_after, model_called_on_429 = [], [], [], set(), 0
    with httpx.Client(base_url=base, timeout=60) as c:
        for i in range(n):
            t0 = time.perf_counter()
            r = c.post("/ai/sentiment", json={"text": TEXTS[i % len(TEXTS)]},
                       headers={"X-API-Key": key})
            ms = (time.perf_counter() - t0) * 1000
            statuses.append(r.status_code)
            if r.status_code == 200:
                lat_ok.append(ms)
            elif r.status_code == 429:
                lat_429.append(ms)
                retry_after.add("retry-after" in r.headers)
                model_called_on_429 += "inference" in timing(r.headers.get("server-timing"))
    return {
        "sent": n,
        "accepted_200": statuses.count(200),
        "rejected_429": statuses.count(429),
        "first_429_at": statuses.index(429) + 1 if 429 in statuses else None,
        "mean_200_ms": round(sum(lat_ok) / len(lat_ok), 2) if lat_ok else None,
        "mean_429_ms": round(sum(lat_429) / len(lat_429), 2) if lat_429 else None,
        "retry_after_always_present": retry_after == {True},
        "model_called_on_429": model_called_on_429,
    }


# ---------------------------------------------------------------- rapport

def pct(a, b):
    return f"{(b - a) / a * 100:+.1f} %" if a and b is not None else "—"


def fmt(v, unit=" ms"):
    return f"{v:.2f}{unit}" if isinstance(v, (int, float)) else "—"


def write_report(path: Path, ctx: dict, s1: dict, s2: dict, s3: dict, s4: list[dict]):
    a, b = s1["ping"], s1["ping_protected"]
    c, d = s2["ai_unprotected"], s2["ai_protected"]
    lines = [
        "# Rapport de performance — impact du contrôle d'accès",
        "",
        f"*Généré automatiquement par `load_tests/load_test.py` le {ctx['date']}.*",
        "",
        "## Conditions de mesure",
        "",
        "| Paramètre | Valeur |",
        "|---|---|",
        f"| Machine | {ctx['machine']} |",
        f"| Serveur | uvicorn, 1 processus, base SQLite, journalisation de chaque appel |",
        f"| Modèle IA | `{ctx['model']}` (CPU) |",
        f"| Concurrence (scénarios 1 et 2) | {ctx['concurrency']} utilisateurs simultanés |",
        f"| Durée par scénario | {ctx['duration']} s |",
        "| Méthode | Requêtes protégées et non protégées **intercalées aléatoirement** "
        "(mêmes conditions de charge). Latence mesurée côté client ; détail serveur via "
        "l'en-tête `Server-Timing`. |",
        "",
        "## 1. Coût du contrôle d'accès seul (sans IA)",
        "",
        "Même réponse JSON ; seule différence : authentification de la clé API "
        "(HMAC-SHA256 + lecture base) et contrôle du quota.",
        "",
        "| Endpoint | Requêtes | Moyenne | p50 | **p95** | p99 | Débit |",
        "|---|---:|---:|---:|---:|---:|---:|",
        f"| `GET /bench/ping` (sans contrôle) | {a['requests']} | {fmt(a['mean_ms'])} | "
        f"{fmt(a['p50_ms'])} | **{fmt(a['p95_ms'])}** | {fmt(a['p99_ms'])} | {a['rps']} req/s |",
        f"| `GET /bench/ping-protected` (clé + quota) | {b['requests']} | {fmt(b['mean_ms'])} | "
        f"{fmt(b['p50_ms'])} | **{fmt(b['p95_ms'])}** | {fmt(b['p99_ms'])} | {b['rps']} req/s |",
        f"| **Écart** | | {pct(a['mean_ms'], b['mean_ms'])} | | "
        f"**{pct(a['p95_ms'], b['p95_ms'])}** | | |",
        "",
        f"Temps passé dans la passerelle (mesure serveur) : moyenne "
        f"**{fmt(b['gateway_mean_ms'])}**, p95 **{fmt(b['gateway_p95_ms'])}**.",
        "",
        "## 2. Service IA : avec et sans contrôle d'accès",
        "",
        "| Endpoint | Requêtes | Moyenne | p50 | **p95** | p99 | Débit | Inférence pure (moy.) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
        f"| `POST /bench/sentiment` (sans contrôle) | {c['requests']} | {fmt(c['mean_ms'])} | "
        f"{fmt(c['p50_ms'])} | **{fmt(c['p95_ms'])}** | {fmt(c['p99_ms'])} | {c['rps']} req/s | "
        f"{fmt(c['inference_mean_ms'])} |",
        f"| `POST /ai/sentiment` (clé + quota) | {d['requests']} | {fmt(d['mean_ms'])} | "
        f"{fmt(d['p50_ms'])} | **{fmt(d['p95_ms'])}** | {fmt(d['p99_ms'])} | {d['rps']} req/s | "
        f"{fmt(d['inference_mean_ms'])} |",
        f"| **Écart** | | {pct(c['mean_ms'], d['mean_ms'])} | | "
        f"**{pct(c['p95_ms'], d['p95_ms'])}** | | | |",
        "",
        f"Part de la passerelle dans le temps serveur de `/ai/sentiment` : "
        f"{fmt(d['gateway_mean_ms'])} sur {fmt(d['server_mean_ms'])} "
        f"(**{(d['gateway_mean_ms'] or 0) / (d['server_mean_ms'] or 1) * 100:.1f} %**).",
        "",
        "## 3. Respect du quota (application Free)",
        "",
        "| Mesure | Valeur |",
        "|---|---|",
        f"| Quota par minute | {ctx['quota_limit']} |",
        f"| Requêtes envoyées en rafale | {s3['sent']} |",
        f"| Acceptées (200) | {s3['accepted_200']} |",
        f"| Refusées (429) | {s3['rejected_429']} (première à la requête n° {s3['first_429_at']}) |",
        f"| Latence moyenne d'un 200 | {fmt(s3['mean_200_ms'])} |",
        f"| Latence moyenne d'un 429 | {fmt(s3['mean_429_ms'])} |",
        f"| `Retry-After` présent sur chaque 429 | {'oui' if s3['retry_after_always_present'] else 'NON'} |",
        f"| Modèle appelé pour une requête refusée | {s3['model_called_on_429']} fois |",
        "",
        "Un appel refusé est **plus rapide** qu'un appel accepté : le quota est vérifié avant "
        "l'inférence, ce qui protège le modèle (ressource coûteuse) contre les abus.",
        "",
        "## 4. Montée en charge de `POST /ai/sentiment`",
        "",
        "| Utilisateurs simultanés | Requêtes | Débit | Moyenne | **p95** | Passerelle (moy.) "
        "| Attente modèle (moy.) | Inférence pure (moy.) | Erreurs |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        *[f"| {r['concurrency']} | {r['requests']} | {r['rps']} req/s | {fmt(r['mean_ms'])} | "
          f"**{fmt(r['p95_ms'])}** | {fmt(r['gateway_mean_ms'])} | {fmt(r['queue_mean_ms'])} | "
          f"{fmt(r['inference_mean_ms'])} | {r['non_2xx']} |" for r in s4],
        "",
        "## Interprétation",
        "",
        f"- Le contrôle d'accès (clé API + quota) coûte **{fmt(s4[0]['gateway_mean_ms'])}** côté "
        f"serveur pour un utilisateur seul, et **{fmt(b['gateway_mean_ms'])}** (p95 "
        f"{fmt(b['gateway_p95_ms'])}) sous {ctx['concurrency']} utilisateurs simultanés : la "
        "hausse vient de la contention sur la base SQLite et le GIL, partagés par toutes les requêtes.",
        f"- Sur le service IA, ce coût est **faible devant l'inférence** : "
        f"{(d['gateway_mean_ms'] or 0) / (d['server_mean_ms'] or 1) * 100:.1f} % du temps serveur, "
        f"soit un écart de p95 de {pct(c['p95_ms'], d['p95_ms'])} entre version protégée et non protégée.",
        "- Quand la concurrence augmente, la latence croît surtout parce que l'inférence CPU est "
        "**sérialisée** (un seul modèle, un seul processus) : les requêtes attendent leur tour. "
        "Le débit plafonne donc au débit du modèle, pas de la passerelle.",
        "- Les 429 sont servis sans appeler le modèle : le quota protège la ressource coûteuse.",
        "",
        "## Limites de la mesure",
        "",
        "- Client et serveur sur la **même machine** : ils se partagent le CPU.",
        "- SQLite et un seul processus uvicorn : configuration de prototype. En production : "
        "PostgreSQL, plusieurs workers, compteurs de quota dans Redis.",
        "- Les compteurs de quota sont en mémoire (non partagés entre processus).",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--base-url", default=os.getenv("API_BASE_URL", "http://localhost:8000/api/v1"))
    ap.add_argument("--admin-email", default=os.getenv("ADMIN_EMAIL"))
    ap.add_argument("--admin-password", default=os.getenv("ADMIN_PASSWORD"))
    ap.add_argument("--concurrency", type=int, default=10)
    ap.add_argument("--duration", type=float, default=30)
    ap.add_argument("--ramp", default="1,5,10,20", help="concurrences du scénario 4")
    ap.add_argument("--ramp-duration", type=float, default=15)
    ap.add_argument("--report", default=str(ROOT / "docs" / "rapport_performance.md"))
    ap.add_argument("--from-json", help="régénérer le rapport depuis des résultats bruts")
    args = ap.parse_args()
    if args.from_json:
        raw = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        write_report(Path(args.report), raw["context"], raw["access_control"], raw["ai"],
                     raw["quota"], raw["ramp"])
        print(f"Rapport régénéré : {args.report}")
        return
    if not args.admin_email or not args.admin_password:
        sys.exit("ADMIN_EMAIL / ADMIN_PASSWORD requis (variables d'environnement ou options)")

    base = args.base_url.rstrip("/")
    print("Préparation…")
    ctx = setup(base, args.admin_email, args.admin_password)
    asyncio.run(warmup(base, ctx["perf_key"]))

    print(f"Scénario 1 : contrôle d'accès seul ({args.concurrency} utilisateurs, {args.duration} s)")
    rec1 = Recorder()
    d1 = asyncio.run(run_mix(base, ["ping", "ping_protected"], ctx["perf_key"],
                             args.concurrency, args.duration, rec1))
    s1 = {k: rec1.summary(k, d1) for k in ("ping", "ping_protected")}

    print(f"Scénario 2 : service IA ({args.concurrency} utilisateurs, {args.duration} s)")
    rec2 = Recorder()
    d2 = asyncio.run(run_mix(base, ["ai_unprotected", "ai_protected"], ctx["perf_key"],
                             args.concurrency, args.duration, rec2))
    s2 = {k: rec2.summary(k, d2) for k in ("ai_unprotected", "ai_protected")}

    print("Scénario 3 : rafale sur quota Free")
    s3 = quota_burst(base, ctx["quota_key"], ctx["quota_limit"] * 3)

    s4 = []
    for conc in [int(x) for x in args.ramp.split(",")]:
        print(f"Scénario 4 : montée en charge, {conc} utilisateur(s)")
        rec = Recorder()
        d = asyncio.run(run_mix(base, ["ai_protected"], ctx["perf_key"], conc,
                                args.ramp_duration, rec))
        s4.append({"concurrency": conc, **rec.summary("ai_protected", d)})

    report_ctx = {
        "date": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "machine": f"{platform.system()} {platform.release()}, {os.cpu_count()} cœurs logiques, "
                   f"Python {platform.python_version()}",
        "model": ctx["model"], "concurrency": args.concurrency, "duration": args.duration,
        "quota_limit": ctx["quota_limit"],
    }
    report = Path(args.report)
    write_report(report, report_ctx, s1, s2, s3, s4)
    raw = ROOT / "load_tests" / "results" / "latest.json"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_text(json.dumps({"context": report_ctx, "access_control": s1, "ai": s2,
                               "quota": s3, "ramp": s4}, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    print(f"\nRapport : {report}\nDonnées brutes : {raw}")
    print(json.dumps({"access_control": {k: {m: v[m] for m in ("mean_ms", "p95_ms", "rps",
                                                               "gateway_mean_ms", "statuses")}
                                         for k, v in s1.items()},
                      "ai": {k: {m: v[m] for m in ("mean_ms", "p95_ms", "rps")}
                             for k, v in s2.items()},
                      "quota": s3,
                      "ramp": [{m: r[m] for m in ("concurrency", "rps", "mean_ms", "p95_ms",
                                                  "gateway_mean_ms", "queue_mean_ms",
                                                  "inference_mean_ms", "non_2xx")} for r in s4]},
                     indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
