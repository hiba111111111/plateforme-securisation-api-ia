"""Démonstration : rafale d'appels au service IA avec une clé API.

    .venv\\Scripts\\python scripts\\demo_burst.py sk_xxxxxxxx_... [-n 12]

L'adresse de l'API est trouvée automatiquement si le projet a été lancé par start.ps1.

Affiche, pour chaque appel : code HTTP, quota restant, Retry-After, code d'erreur,
temps total et temps passerelle. Permet de montrer en direct le passage à 429, puis le
401 après révocation de la clé ou suspension du compte.
La clé est passée en argument et n'est ni affichée en entier ni écrite sur disque.
"""
import argparse
import os
import time
from pathlib import Path

import httpx


def default_base_url() -> str:
    """API_BASE_URL, sinon l'adresse choisie par start.ps1 (.run/api_url.txt)."""
    if os.getenv("API_BASE_URL"):
        return os.environ["API_BASE_URL"]
    run_file = Path(__file__).resolve().parent.parent / ".run" / "api_url.txt"
    if run_file.exists():
        return run_file.read_text(encoding="ascii").strip()
    return "http://127.0.0.1:8000/api/v1"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("api_key")
    ap.add_argument("-n", type=int, default=12, help="nombre d'appels (défaut 12)")
    ap.add_argument("--base-url", default=default_base_url(),
                    help="défaut : API_BASE_URL, sinon l'adresse écrite par scripts/start.ps1")
    ap.add_argument("--text", default="Le service est rapide et vraiment excellent !")
    args = ap.parse_args()

    print(f"Clé {args.api_key[:11]}… — {args.n} appels à POST /ai/sentiment\n")
    print(f"{'#':>3}  {'HTTP':>4}  {'restant':>7}  {'Retry-After':>11}  {'total':>8}  "
          f"{'passerelle':>10}  résultat")
    with httpx.Client(base_url=args.base_url, timeout=30) as c:
        for i in range(1, args.n + 1):
            t0 = time.perf_counter()
            r = c.post("/ai/sentiment", json={"text": args.text},
                       headers={"X-API-Key": args.api_key})
            total = (time.perf_counter() - t0) * 1000
            timing = dict(p.split(";dur=") for p in r.headers.get("Server-Timing", "").split(", ")
                          if ";dur=" in p)
            body = r.json()
            result = (f"{body['data']['label_fr']} ({body['data']['confidence']:.0%})"
                      if body.get("success") else body["error"]["code"])
            print(f"{i:>3}  {r.status_code:>4}  {r.headers.get('X-RateLimit-Remaining', '-'):>7}  "
                  f"{r.headers.get('Retry-After', '-'):>11}  {total:>6.0f}ms  "
                  f"{float(timing.get('gateway', 0)):>8.1f}ms  {result}")


if __name__ == "__main__":
    main()
