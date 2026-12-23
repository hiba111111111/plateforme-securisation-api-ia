"""Crée un fichier .env à partir de .env.example en générant les secrets manquants.

    python scripts/generate_env.py              # écrit ./.env (refuse d'écraser)
    python scripts/generate_env.py --out x.env  # autre destination

- JWT_SECRET_KEY, API_KEY_PEPPER et PORTAL_PROXY_SECRET : 64 octets aléatoires (`secrets`).
- Si .env existe déjà, il n'est jamais écrasé : seuls les secrets ajoutés depuis
  (ex. PORTAL_PROXY_SECRET) sont complétés, sans être affichés.
- ADMIN_PASSWORD : aléatoire, conforme à la politique (minuscule, majuscule, chiffre).
- Le mot de passe admin est affiché UNE fois dans la console ; il reste dans .env,
  qui est ignoré par Git.
"""
import argparse
import secrets
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Secrets apparus après la première version : complétés aussi dans un .env existant
LATER_SECRETS = ("PORTAL_PROXY_SECRET",)


def admin_password() -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pwd = "".join(secrets.choice(alphabet) for _ in range(20))
        if (any(c.islower() for c in pwd) and any(c.isupper() for c in pwd)
                and any(c.isdigit() for c in pwd)):
            return pwd


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / ".env"))
    ap.add_argument("--admin-email", default="admin@example.com")
    args = ap.parse_args()
    out = Path(args.out)
    if out.exists():
        text = out.read_text(encoding="utf-8")
        keys = {l.split("=", 1)[0].strip() for l in text.splitlines() if "=" in l}
        missing = {k: secrets.token_urlsafe(64) for k in LATER_SECRETS if k not in keys}
        if not missing:
            print(f"{out} existe déjà : rien n'est modifié.")
            return 0
        raw = out.read_bytes()
        eol = b"\r\n" if b"\r\n" in raw else b"\n"
        addition = (b"" if raw.endswith((b"\n", b"\r")) else eol) + b"".join(
            f"{k}={v}".encode() + eol for k, v in missing.items())
        with out.open("ab") as f:  # ajout à la fin : le reste du fichier n'est pas réécrit
            f.write(addition)
        print(f"{out} existe déjà : secret(s) ajouté(s) sans affichage : {', '.join(missing)}")
        return 0

    generated = {
        "JWT_SECRET_KEY": secrets.token_urlsafe(64),
        "API_KEY_PEPPER": secrets.token_urlsafe(64),
        "ADMIN_EMAIL": args.admin_email,
        "ADMIN_PASSWORD": admin_password(),
        **{k: secrets.token_urlsafe(64) for k in LATER_SECRETS},
    }
    lines = []
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        key = line.split("=", 1)[0].strip()
        if key in generated and line.strip().endswith("="):
            line = f"{key}={generated[key]}"
        lines.append(line)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"{out} créé avec des secrets aléatoires.")
    print(f"  Compte administrateur : {generated['ADMIN_EMAIL']}")
    print(f"  Mot de passe          : {generated['ADMIN_PASSWORD']}")
    print("  (conservé dans .env — ne jamais le committer)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
