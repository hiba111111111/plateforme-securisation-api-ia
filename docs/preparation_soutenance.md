# Préparation de la soutenance — 23/12/2026

Groupe 13 · Berni Hiba · Azoulay Zineb · Zouhairi Omar · Encadrant : Pr. Yassine Rhazali

Déroulé : **présentation ~12 min** (16 diapositives) → **démonstration ~8 min** → **questions**.
Supports : [Soutenance_Groupe13.pptx](Soutenance_Groupe13.pptx) (notes de l'orateur sous chaque
diapositive), [demo.md](demo.md) (démonstration minute par minute), [rapport technique](Rapport_Technique_Groupe13.docx).

---

## 1. Le projet en 30 secondes (à savoir par cœur, les trois)

> « Un modèle d'IA coûte du calcul à chaque appel. L'exposer sans contrôle, c'est laisser
> n'importe qui l'utiliser, sans limite et sans trace. Nous avons construit une **passerelle de
> sécurité** placée devant un service d'IA d'analyse de sentiment. Elle **identifie** chaque
> appel par une clé API, **limite** la consommation par des quotas, **trace** chaque appel sans
> jamais enregistrer de secret, et permet à l'administrateur de **couper un accès
> instantanément**. Le tout pour seulement **1 % du temps** d'un appel IA. »

**Image à garder en tête :** le service IA est une salle de sport, notre projet est l'agent à
l'entrée. Il vérifie la carte (clé API), compte les entrées (quota), note tout dans un cahier
(journal) et obéit au directeur (administrateur).

---

## 2. Calendrier

| Jour | À faire | Qui |
|---|---|---|
| **Sam 19/12** | Lire ce document. Chacun lit les notes de **ses** diapositives dans le PowerPoint. | les 3 |
| **Dim 20/12** | Chacun répète sa partie **à voix haute, chronométrée**, sans lire. Faire le test de la plateforme (§ 6). | chacun |
| **Lun 21/12** | **Répétition complète n° 1** : présentation + démo + 10 questions du § 7 posées par les autres. Noter ce qui bloque. | ensemble |
| **Mar 22/12** | **Répétition complète n° 2**, chronométrée (objectif : 20 min). Préparation de la veille (§ 8). | ensemble |
| **Mer 23/12** | Arriver 30 min en avance, checklist du jour J (§ 8). | les 3 |

Règle d'or : **ne jamais lire les diapositives**. Une phrase par diapositive, le chiffre clé, et
on passe.

---

## 3. Qui dit quoi

### Hiba — contexte, besoins, architecture (diapositives 1 à 6, ~4 min)

| # | Diapositive | La phrase à dire (simple) |
|---:|---|---|
| 1 | Titre | « Bonjour, nous sommes le groupe 13 : Hiba Berni, Zineb Azoulay et Omar Zouhairi. Notre projet : une plateforme qui protège un service d'IA. » |
| 2 | Le problème | « Trois risques : chaque appel coûte du calcul, une clé peut fuiter, et sans journal on ne sait pas qui a fait quoi. » |
| 3 | Objectifs | « Cinq verbes : **identifier, limiter, tracer, révoquer, mesurer**. Toute la suite reprend ces cinq points. » |
| 4 | Rôles | « Trois rôles : consommateur, développeur, administrateur, avec 5, 8 et 14 permissions. Chaque page de l'API exige une permission précise. » |
| 5 | Architecture | « Le portail n'a **aucun pouvoir** : c'est l'API qui décide de tout. Même si on contourne le portail, l'API refuse. » |
| 6 | Parcours d'un appel | « Un appel passe 4 contrôles : la clé, le compte, le quota, puis seulement le modèle. **Le quota est vérifié avant le modèle** : un appel refusé ne coûte rien. » |

Transition : « Zineb va maintenant détailler comment chaque contrôle est sécurisé. »

### Zineb — sécurité (diapositives 7 à 11, ~4 min 30)

| # | Diapositive | La phrase à dire (simple) |
|---:|---|---|
| 7 | Clés API | « Une clé n'est **affichée qu'une fois**. En base, on garde seulement son empreinte, comme une empreinte digitale : on peut vérifier la clé, mais pas la retrouver. » |
| 8 | Sessions | « Après connexion, l'utilisateur reçoit un jeton de 15 minutes et un jeton de renouvellement. Si un ancien jeton de renouvellement est réutilisé, c'est qu'il a été volé : on coupe tout. » |
| 9 | Quotas | « Trois limites : par minute, heure et jour. Elles sont partagées par toutes les clés d'une application : créer plus de clés ne donne pas plus d'appels. » |
| 10 | Modèle de menace | « Nous avons listé 36 menaces avec la méthode STRIDE, et pour chacune : la protection et le test qui la prouve. » |
| 11 | Service IA | « DistilBERT analyse le sentiment d'un texte. Il se trompe parfois, par exemple sur le sarcasme : nous l'**affichons** au lieu de le cacher. » |

Transition : « Omar va montrer comment nous avons vérifié tout cela. »

### Omar — validation, performance, démonstration (diapositives 12 à 16 + démo, ~3 min 30 + 8 min)

| # | Diapositive | La phrase à dire (simple) |
|---:|---|---|
| 12 | Tests | « 275 tests automatisés, 97 % du code testé, et un audit qui prouve qu'aucun des 11 secrets n'apparaît dans les journaux ni en base. » |
| 13 | Performance | « La sécurité coûte environ 5 millisecondes, soit **1 % du temps** d'un appel IA. C'est le modèle qui est lent, pas la sécurité. » |
| 14 | Ce que la mesure a révélé | « Le test de charge a trouvé trois bugs invisibles aux tests normaux. Nous les avons corrigés : zéro erreur sur plus de 7 300 requêtes. » |
| 15 | Limites | « C'est un prototype. Pour la production : Redis, PostgreSQL, HTTPS, double authentification pour l'admin. » |
| 16 | Démonstration | « Passons à la démonstration. » |

Omar pilote la démonstration ; Hiba tient la fenêtre admin ; Zineb commente.

---

## 4. Le vocabulaire à comprendre (pas à réciter)

| Mot | Explication simple |
|---|---|
| **API** | Une porte d'entrée pour qu'un programme utilise un service. Ici : envoyer un texte, recevoir « positif » ou « négatif ». |
| **Clé API** | Le mot de passe d'une **application** (pas d'une personne). Envoyé dans l'en-tête `X-API-Key`. |
| **JWT** | Le badge temporaire (15 min) d'une **personne** connectée au portail. |
| **Refresh token** | Le ticket qui permet d'obtenir un nouveau badge sans retaper son mot de passe (7 jours). |
| **Hachage, empreinte** | Transformation à sens unique : on peut vérifier un secret, jamais le retrouver. |
| **Argon2id** | L'algorithme qui hache les **mots de passe**, volontairement lent pour décourager les pirates. |
| **HMAC + pepper** | L'empreinte des **clés API** : rapide, avec un secret supplémentaire gardé hors de la base. |
| **Quota** | Le nombre d'appels autorisés par minute, heure et jour. |
| **RBAC** | Contrôle d'accès par rôles : chaque rôle a une liste de permissions. |
| **401** | « Je ne sais pas qui tu es » (pas de clé, clé fausse ou révoquée). |
| **403** | « Je sais qui tu es, mais tu n'as pas le droit » (permission manquante, compte suspendu). |
| **404** | « Ça n'existe pas » : réponse donnée aussi pour la ressource d'un autre, pour ne pas révéler qu'elle existe. |
| **429** | « Trop de demandes » : quota dépassé, avec `Retry-After` = combien de secondes attendre. |
| **STRIDE** | Méthode pour lister les menaces : usurpation, altération, répudiation, fuite d'information, déni de service, élévation de privilèges. |
| **p95** | 95 % des appels sont plus rapides que cette valeur. Plus parlant que la moyenne, car il montre les cas lents. |
| **Middleware** | Code exécuté sur **chaque** requête : identifiant, en-têtes de sécurité, mesure du temps, journal. |
| **DistilBERT** | Version allégée de BERT, un modèle de langage ; ici entraîné à reconnaître le sentiment d'un texte. |

---

## 5. La démonstration

Suivre [demo.md](demo.md). Résumé en 6 temps :

1. Inscription d'un compte **développeur** (montrer le refus du mot de passe faible).
2. Création d'une application et d'une clé → **la clé n'est affichée qu'une fois**.
3. Bac à sable : un texte positif, puis le sarcasme (limite assumée).
4. Terminal : `demo_burst.py` → 10 × `200` puis `429`.
5. Tableau de bord : refus `QUOTA_EXCEEDED`, latence p95.
6. Admin : **suspendre** le compte → `403` immédiat, la session du développeur est coupée.

Si quelque chose casse : on ne panique pas, on dit « c'est justement ce que le plan B prévoit » et
on passe aux captures `docs/captures/` (voir le plan B dans demo.md).

---

## 6. Vérifier que tout marche (la veille)

```powershell
cd C:\Users\Admin\Desktop\S9\dev\projet-5-dev
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
.venv\Scripts\python scripts\verif_plateforme.py        # doit afficher 41 / 41
```

Puis remettre la base à zéro pour une démo propre :

```powershell
powershell -ExecutionPolicy Bypass -File scripts\stop.ps1
Remove-Item backend\apisec.db*
powershell -ExecutionPolicy Bypass -File scripts\start.ps1   # le compte admin est recréé depuis .env
```

Le mot de passe admin : `Select-String "ADMIN_" .env`.

---

## 7. Questions probables du jury

### Questions générales

| Question | Réponse courte |
|---|---|
| Résumez votre projet. | Le pitch du § 1. |
| Pourquoi ce sujet est-il important ? | Les entreprises exposent de plus en plus de modèles d'IA par API ; chaque appel coûte, et une clé volée ou un client abusif peut coûter cher ou bloquer le service. |
| Quelle est la différence entre authentification et autorisation ? | Authentification : **qui es-tu ?** (clé, mot de passe). Autorisation : **as-tu le droit ?** (permissions). 401 contre 403. |
| Pourquoi FastAPI ? | Validation automatique des données, documentation Swagger générée, système de dépendances idéal pour chaîner les contrôles de sécurité. |
| Pourquoi Streamlit pour le portail ? | Rapide à développer en Python. Et le portail n'a aucun privilège : la sécurité est entièrement dans l'API. |
| Pourquoi SQLite ? | Suffisant pour un prototype, sans installation. Le code passe à PostgreSQL en changeant `DATABASE_URL` et en installant le pilote `psycopg` ; le code SQLAlchemy ne change pas. |
| Comment vous êtes-vous réparti le travail ? | Répondre honnêtement, chacun sa partie, en cohérence avec la répartition des diapositives. |
| Qu'avez-vous appris ? | Que la sécurité se **prouve** par des tests ; que la mesure révèle des bugs invisibles autrement ; qu'il faut documenter les limites d'un modèle d'IA. |
| Avez-vous utilisé une IA pour développer ? | Répondre **honnêtement**, selon les règles du module. Si oui : dire comment, et montrer que vous comprenez et avez vérifié chaque partie (tests, démonstration). |

### Questions techniques

| Question | Réponse courte |
|---|---|
| Comment est stocké un mot de passe ? | Jamais en clair : empreinte **Argon2id**, l'algorithme recommandé par l'OWASP. |
| Pourquoi pas Argon2id aussi pour les clés API ? | Une clé a 256 bits d'aléa : impossible à deviner, donc un hachage lent n'apporte rien et ralentirait chaque appel. HMAC + pepper suffit et reste rapide. |
| Si la base de données est volée ? | Le pirate n'obtient que des empreintes. Sans le pepper, stocké hors de la base (dans `.env`), il ne peut même pas tester des clés. |
| Comment révoquer un JWT, qui est sans état ? | Chaque JWT contient une **version**. Suspendre le compte ou changer son rôle incrémente la version en base : les anciens JWT sont refusés à la requête suivante. |
| Et si on vole un refresh token ? | Il change à chaque utilisation. Si un ancien est présenté, la plateforme comprend qu'il y a vol et révoque tous les jetons de l'utilisateur. |
| Pourquoi 404 et pas 403 pour la ressource d'un autre ? | Pour ne pas confirmer qu'elle existe : un attaquant ne peut pas deviner les identifiants. |
| Comment évitez-vous la force brute ? | Verrouillage du compte après 5 échecs pendant 15 min, plus 20 tentatives par minute et par IP. |
| Un attaquant peut-il savoir si un e-mail est inscrit ? | Pas à la connexion : même message et même temps de réponse pour un e-mail inconnu. (À l'inscription, oui : limite documentée.) |
| Comment fonctionnent les quotas ? | Trois compteurs (minute, heure, jour) par application, alignés sur l'horloge. Vérifiés tous ensemble avant le modèle. |
| Un appel refusé consomme-t-il le quota ? | Un appel refusé **par le quota** non. Un appel **mal formé** (texte invalide, `422`) oui : cela empêche de saturer l'API avec des requêtes invalides. |
| Et avec plusieurs serveurs ? | Les compteurs sont en mémoire, donc propres à un serveur. En production : Redis. C'est une limite documentée. |
| Fenêtre fixe : quel défaut ? | À la frontière de deux minutes, on peut faire 2 × la limite en peu de temps. C'est borné par les fenêtres heure et jour. |
| Que contient le journal ? | Qui, quelle application, le **préfixe** de la clé, la route, le code HTTP, les durées, l'IP. Jamais de mot de passe, de jeton, de clé complète ni le texte analysé. |
| Comment avez-vous prouvé qu'aucun secret n'est journalisé ? | Un audit rejoue un scénario sur un vrai serveur et cherche chacun des 11 secrets dans les journaux et dans toutes les tables : aucun trouvé. |
| Comment avez-vous mesuré l'impact du contrôle d'accès ? | Deux endpoints identiques, l'un protégé, l'autre non, appelés en alternance aléatoire sous la même charge. Résultat : +4,1 % sur le p95, 1 % du temps serveur. |
| Pourquoi la latence monte avec la charge ? | Le modèle traite une requête à la fois sur le processeur (~11 par seconde). Le reste est de l'attente devant le modèle ; la passerelle reste à 5–15 ms. |
| Et HTTPS ? | En production, un reverse proxy (Nginx) termine le TLS ; l'application envoie déjà l'en-tête HSTS en mode production. |
| Que se passe-t-il si le modèle n'est pas chargé ? | L'API démarre quand même ; l'endpoint IA répond `503 AI_SERVICE_UNAVAILABLE` (avec `Retry-After: 30`) jusqu'à ce que le modèle soit prêt. |
| Pourquoi le modèle se trompe sur le sarcasme ? | Il juge les mots (« bravo », « génial ») sans comprendre l'ironie. On l'indique dans chaque réponse, et l'indicateur `is_uncertain` signale les prédictions peu sûres. |

Si vous ne savez pas : « Bonne question ; ce n'est pas implémenté dans notre prototype, mais on
le ferait ainsi… » ou « Je ne suis pas sûr, mon collègue qui a travaillé sur cette partie peut
préciser ». Ne jamais inventer.

---

## 8. Checklist

### La veille (22/12)

- [ ] `verif_plateforme.py` affiche 41 / 41 (§ 6), puis base remise à zéro.
- [ ] PowerPoint ouvert une fois en mode diaporama, sans problème d'affichage.
- [ ] Copie du PowerPoint, du rapport Word et des captures sur une **clé USB**.
- [ ] Ordinateur chargé, chargeur dans le sac, mises à jour Windows faites.
- [ ] Le modèle IA est déjà téléchargé (pas besoin de Wi-Fi le jour J).

### Le jour J, 15 minutes avant

- [ ] `scripts\start.ps1`, puis attendre `ready` sur `…/api/v1/ai/info`.
- [ ] **Un appel de préchauffage** dans le bac à sable.
- [ ] Navigateur 1 sur le portail (développeur) ; navigateur 2 en fenêtre privée (admin, déjà connecté).
- [ ] Terminal ouvert à la racine du projet, police agrandie (Ctrl + molette).
- [ ] Zoom du navigateur à 125 %, notifications coupées, autres applications fermées.
- [ ] Le PowerPoint ouvert sur la diapositive 1.

---

## 9. Auto-évaluation (se poser les questions entre vous)

1. Quels sont les 5 verbes du projet ?
2. Différence entre une clé API et un JWT ?
3. Pourquoi la clé n'est-elle affichée qu'une fois ?
4. Que signifient 401, 403, 404 et 429 dans notre projet ?
5. Que se passe-t-il quand l'admin suspend un compte ?
6. Combien de permissions pour chaque rôle ?
7. Pourquoi le quota est-il vérifié avant le modèle ?
8. Que veut dire p95, et quelle est notre valeur clé de performance ?
9. Citez deux bugs trouvés par le test de charge.
10. Citez trois limites du prototype et leur solution.

Réponses : 1. § 1 · 2. § 4 · 3. diapositive 7 · 4. § 4 · 5. § 7 « révoquer un JWT » ·
6. 5 / 8 / 14 · 7. diapositive 6 · 8. § 4 et diapositive 13 · 9. diapositive 14 · 10. diapositive 15.
