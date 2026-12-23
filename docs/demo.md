# Script de démonstration — soutenance du 23/12/2026

Durée cible : **8 minutes**. Fil conducteur : *une application cliente consomme le service IA ;
on montre qu'elle est identifiée, limitée, tracée, et qu'on peut lui couper l'accès instantanément.*

## Préparation (la veille et 15 minutes avant)

| ✓ | Action |
|:-:|---|
| ☐ | `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1` déjà exécuté ; modèle téléchargé (≈ 540 Mo, **pas de Wi-Fi requis ensuite**) |
| ☐ | Base remise à zéro : supprimer `backend\apisec.db*` |
| ☐ | `powershell -ExecutionPolicy Bypass -File scripts\start.ps1` → **noter les adresses affichées** (ports choisis automatiquement s'ils sont occupés) ; attendre `ready` sur `…/api/v1/ai/info` |
| ☐ | **Navigateur 1** (normal) : adresse « Portail » affichée par `start.ps1` — compte développeur |
| ☐ | **Navigateur 2** (fenêtre privée) : même adresse — compte admin (mot de passe dans `.env`) |
| ☐ | **Terminal** ouvert à la racine du projet, police agrandie |
| ☐ | Zoom navigateur 125 %, notifications coupées, écran en double affichage |
| ☐ | **Préchauffage** : un appel dans le bac à sable (le 1ᵉʳ appel prend ~2 s, les suivants ~60 ms) |
| ☐ | Plan B prêt : `docs/captures/*.png` + `load_tests/results/latest.json` |

## Déroulé

### 1. Inscription et rôles — 1 min (navigateur 1)

1. *S'inscrire* : `demo@groupe13.ma`, rôle **Développeur**, mot de passe faible `abc` →
   message de validation (politique de mot de passe).
2. Mot de passe valide → connexion.
3. **Montrer le menu** : 6 pages. *« Un consommateur n'en verrait que 4, l'admin 10 : le menu
   est construit à partir des permissions renvoyées par l'API, et l'API les revérifie. »*

### 2. Application et clé — 1 min 30

1. *Applications & clés* → *Nouvelle application* « Avis clients » → plan **Free**,
   quota 10/min · 100/h · 1000/jour.
2. *Générer* une clé « production ».
3. **Point clé** : *« La clé n'est affichée qu'une fois. En base, il n'y a que son
   empreinte HMAC. »* → copier la clé, cliquer *J'ai copié la clé* → elle disparaît, seul le
   préfixe `sk_xxxxxxxx` reste.

### 3. Appel du service IA — 1 min

1. *Bac à sable IA* : coller la clé, texte « Le service est rapide et vraiment excellent ! »
   → **positif 99 %**.
2. Texte sarcastique « Bravo, encore une panne, vraiment génial... » → **positif** :
   *« Le modèle a des limites connues ; chaque réponse les liste, et en dessous de 60 % de
   confiance la prédiction est marquée incertaine. »*
3. Montrer le temps **passerelle** (~5 ms) contre **inférence** (~60 ms).

### 4. Quota et 429 — 1 min 30 (terminal)

```powershell
.venv\Scripts\python scripts\demo_burst.py sk_COLLER_LA_CLE -n 12
```

L'adresse de l'API est trouvée automatiquement. Résultat attendu : les appels restants (10 moins ceux du bac à sable) en `200`, puis
`429 QUOTA_EXCEEDED`, `restant 0`, `Retry-After` en secondes.
*« Le refus coûte 15 ms au lieu de 60 : le quota est vérifié avant le modèle, qui n'est
jamais appelé pour un appel refusé. »*

### 5. Supervision — 1 min (navigateur 1)

1. *Tableau de bord* : appels, **refus par motif** (`QUOTA_EXCEEDED`), latence moyenne et
   **p95**, jauge de quota pleine.
2. *Historique des appels* : chaque ligne montre le **préfixe** de la clé, jamais la clé ;
   jamais le texte analysé.

### 6. Administration et révocation immédiate — 1 min 30 (navigateur 2, admin)

1. *Vue d'ensemble* : utilisateurs, applications, clés actives, appels sur 24 h.
2. *Applications & quotas* : passer « Avis clients » en **Pro** (60/min) → relancer
   `demo_burst.py -n 3` → `200` à nouveau : **effet immédiat**, sans redémarrage.
3. *Utilisateurs* : **suspendre** `demo@groupe13.ma`.
4. Relancer `demo_burst.py -n 2` → `403 ACCOUNT_DISABLED`.
5. Navigateur 1 : cliquer sur n'importe quelle page → **session terminée**, retour à la
   connexion : *« Le JWT n'avait pas expiré : la suspension incrémente une version
   embarquée dans le jeton, il est refusé dès la requête suivante. »*

### 7. Conclusion — 30 s

Ouvrir `docs/rapport_performance.md` : *« Le contrôle d'accès représente 1 % du temps
d'un appel IA, +4 % sur le p95. 275 tests automatisés, 97 % de couverture, aucun secret
dans les journaux, vérifié sur serveur réel. »*

## Questions probables du jury

| Question | Réponse courte |
|---|---|
| Pourquoi HMAC et pas bcrypt pour les clés ? | Une clé a 256 bits d'aléa : impossible à deviner, un hachage lent n'apporte rien et ralentirait chaque appel. Le pepper, hors base, rend une copie de la base inutilisable. Les **mots de passe**, eux, sont en Argon2id. |
| Comment révoquez-vous un JWT, qui est sans état ? | `token_version` dans le jeton, comparé à celui de l'utilisateur (lu de toute façon pour le rôle). Suspension ou changement de rôle → incrément → tous ses JWT refusés. |
| Que se passe-t-il si on vole un refresh token ? | Rotation à chaque usage : quand le voleur ou la victime réutilise l'ancien, la réutilisation est détectée et toute la famille est révoquée. |
| Pourquoi 404 et pas 403 sur la ressource d'autrui ? | Ne pas confirmer l'existence de la ressource (énumération des identifiants). |
| Vos quotas tiennent-ils avec plusieurs serveurs ? | Non, ils sont en mémoire. En production : Redis avec `INCR` + `EXPIRE`. C'est une limite documentée. |
| Pourquoi fenêtre fixe et pas fenêtre glissante ? | Simple, déterministe, testable ; défaut connu : rafale possible à la frontière de deux fenêtres (2× la limite), bornée par les fenêtres heure et jour. |
| Comment avez-vous mesuré l'impact du contrôle d'accès ? | Deux endpoints identiques, l'un protégé, l'autre non, appelés en **alternance aléatoire** sous la même charge ; temps serveur décomposé via `Server-Timing`. |
| Pourquoi la latence monte-t-elle avec la charge ? | L'inférence CPU est sérialisée : le débit plafonne à ~11 req/s. La passerelle reste à 5–15 ms ; tout le reste est de l'attente devant le modèle. |
| Le test de charge a-t-il servi à quelque chose ? | Il a trouvé 3 défauts de concurrence (verrou SQLite, pool de connexions, mesure faussée), invisibles aux tests fonctionnels. |
| HTTPS ? | Terminé par un reverse proxy en déploiement ; l'application émet HSTS en mode production. |

## Plan B

| Incident | Réaction |
|---|---|
| Le modèle ne charge pas | `scripts\stop.ps1` puis `scripts\start.ps1 -NoAI` : toute la sécurité se démontre (401, 429, révocation), l'endpoint IA renvoie 503 proprement — c'est aussi une démonstration |
| Le portail ne répond pas | Swagger (adresse « API » affichée par `start.ps1`) + `demo_burst.py` |
| Rien ne démarre | captures `docs/captures/` + rapports de tests et de performance |
