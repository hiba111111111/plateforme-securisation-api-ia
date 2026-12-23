# Plan de la présentation — soutenance du 23/12/2026

Format : **15 diapositives, ~12 minutes** + démonstration 8 min ([demo.md](demo.md)) + questions.
Principe : une idée par diapositive, un chiffre ou un schéma plutôt qu'un paragraphe.

| # | Titre | Contenu à l'écran | Message oral (à dire) | Durée |
|---:|---|---|---|---:|
| 1 | **Plateforme de gestion et de sécurisation des APIs intelligentes** | Groupe 13, membres, encadrant (Pr. Yassine Rhazali), date | — | 0:15 |
| 2 | **Le problème** | 3 icônes : 💸 un appel IA coûte du calcul · 🔑 une clé fuit · 📈 un client abuse | « Exposer un modèle d'IA sans contrôle, c'est offrir du calcul gratuit et perdre la trace des accès. » | 0:45 |
| 3 | **Objectifs** | Identifier · Limiter · Tracer · Révoquer · Mesurer | Les 5 verbes structurent la suite. | 0:30 |
| 4 | **Acteurs et rôles** | diagramme de cas d'utilisation ([architecture.md §1](architecture.md)) + 5 / 8 / 14 permissions | « Des permissions explicites, pas des rôles codés en dur ; inclusion stricte consommateur ⊂ développeur ⊂ admin. » | 0:45 |
| 5 | **Architecture** | diagramme en couches ([architecture.md §2](architecture.md)) | « Le portail n'a aucun privilège : c'est un client HTTP comme un autre. Toute décision est prise par l'API. » | 1:00 |
| 6 | **Le parcours d'un appel protégé** | diagramme de séquence ([architecture.md §4](architecture.md)) | clé → permission → quota → *commit* → modèle → journal. « Le quota est vérifié **avant** le modèle. » | 1:00 |
| 7 | **Clés API** | `sk_ab12cd34_••••••••` ; capture 01 « affichée une seule fois » | préfixe public pour retrouver et journaliser, empreinte HMAC + pepper pour vérifier ; révocation immédiate. | 0:45 |
| 8 | **Sessions** | JWT 15 min + refresh 7 j ; schéma de rotation et détection de vol ([architecture.md §5](architecture.md)) | « Un refresh token réutilisé = vol probable → toute la famille est révoquée. `token_version` révoque les JWT instantanément. » | 1:00 |
| 9 | **Quotas** | tableau Free / Pro / Enterprise ; 3 fenêtres ; chiffres 10 acceptés / 20 refusés, 16 ms contre 280 ms | « Partagés entre les clés d'une application : multiplier les clés ne contourne rien. » | 0:45 |
| 10 | **Modèle de menace** | grille STRIDE 6 lignes × (menace phare, contre-mesure) + « 36 menaces, chacune reliée à un test » | Une phrase par lettre ; insister sur I (aucun secret dans les journaux) et E (22 tentatives d'escalade testées). | 1:15 |
| 11 | **Service IA** | DistilBERT multilingue ; exemple de réponse ; tableau des 4 erreurs connues | « On documente les erreurs du modèle au lieu de les cacher ; `is_uncertain` en attrape 3 sur 4. » | 0:45 |
| 12 | **Tests** | 275 tests · 97 % de couverture · 11/11 secrets absents · 54 requêtes Postman | Plan minimal de la fiche couvert à 100 %. | 0:45 |
| 13 | **Performance** | graphique en barres p95 sans / avec contrôle (1 090 / 1 135 ms) ; **+4,1 % / 1 % du temps serveur** | « Le contrôle d'accès coûte 5 ms ; le facteur limitant est le modèle, ~11 req/s sur CPU. » | 1:00 |
| 14 | **Ce que la mesure a révélé** | 3 défauts trouvés par le test de charge, avant / après (passerelle 199 → 15 ms ; 500 → 0) | « Des bugs invisibles aux tests fonctionnels, visibles à 10 utilisateurs simultanés. » | 0:45 |
| 15 | **Limites et perspectives** | Redis, PostgreSQL, TLS, MFA admin, gestionnaire de secrets, GPU | Ce qui manque pour la production, et comment le faire. → **Démonstration** | 0:45 |

## Graphiques à produire

| Diapositive | Données | Source |
|---|---|---|
| 13 | p95 et moyenne : `/bench/sentiment` contre `/ai/sentiment` | `load_tests/results/latest.json` → `ai` |
| 13 (option) | montée en charge : débit et décomposition passerelle / attente / inférence à 1, 5, 10, 20 utilisateurs | `latest.json` → `ramp` |
| 9 | 30 requêtes : 10 × 200 puis 20 × 429 | `latest.json` → `quota` |

## Répartition de la parole (groupe de 3)

| Partie | Diapositives | Orateur |
|---|---|---|
| Contexte, besoins, architecture | 1 – 6 | Berni Hiba |
| Sécurité | 7 – 11 | Azoulay Zineb |
| Validation, performance, démonstration | 12 – 15 + démo | Zouhairi Omar |
