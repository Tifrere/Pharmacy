# NEURYNEX Pharmacy

Plateforme autonome de gestion et d'intelligence pour pharmacies, développée par CARIBEXA.
Pilote en Haïti : montants stockés en HTG avec affichage USD au taux du jour, interface en français et en anglais (sélecteur FR / EN), journées comptées à l'heure d'Haïti.

Stack : FastAPI + SQLAlchemy 2 + PostgreSQL 16 (multi-tenant avec RLS) · Next.js 14 / TypeScript / Tailwind.

```
apps/api      API FastAPI, migrations Alembic (0001 à 0010), tests pytest
apps/web      Interface Next.js (tableau de bord futuriste, référentiels, ventes, stocks)
infra/docker  docker-compose (Postgres, Redis, API, Web)
docs/         Guide du tableau de bord et captures
```

## Démarrer sous WSL (Windows)

### 1. Prérequis (une seule fois)

1. Installer **Docker Desktop** pour Windows.
2. Docker Desktop → *Settings* → *General* : cocher **Use the WSL 2 based engine**.
3. *Settings* → *Resources* → *WSL integration* : activer votre distribution (Ubuntu).
4. Dans le terminal Ubuntu, vérifier : `docker --version` et `docker compose version`.

Travaillez **dans le système de fichiers Linux** (par exemple `~/projets/pharmacy`) et non sous `/mnt/c/...` : c'est beaucoup plus rapide et le rechargement à chaud fonctionne.

### 2. Lancer l'application

```bash
cd ~/projets/pharmacy
cp apps/api/.env.example apps/api/.env
cp apps/web/.env.example apps/web/.env.local

cd infra/docker
docker compose up -d --build        # Postgres, Redis, API (migrations auto), Web
docker compose logs -f api          # attendre « Application startup complete »
```

### 3. Charger les données de démonstration

```bash
docker compose exec api python -m scripts.seed_demo                 # 2 pharmacies, utilisateurs, stock
docker compose exec api python -m app.services.seed_dashboard_demo demo   # 30 jours de ventes pour le tableau de bord
```

Pour **repartir de zéro** avec les données de démonstration à jour (efface toutes les pharmacies de la base, dev uniquement) :

```bash
docker compose exec api alembic upgrade head
docker compose exec api python -m scripts.reset_demo --yes
```

### 4. Ouvrir

- Interface : http://localhost:3000
- API (documentation interactive) : http://localhost:8000/docs
- Connexion démo : pharmacie `demo`, e-mail `admin.demo@example.com`, mot de passe `demo12345`
  (seconde pharmacie : `demo2` / `admin.demo2@example.com` / `demo12345`)

### 5. Lancer les tests

Les tests vident les tables : ils tournent sur une base séparée `neurynex_test`, créée automatiquement au premier démarrage de Postgres.

```bash
docker compose exec api ./scripts/run_tests.sh
docker compose exec api ruff check app tests
```

Si la base `neurynex_test` n'existe pas (volume Postgres créé avant ce dépôt) :
`docker compose exec db psql -U neurynex -c "CREATE DATABASE neurynex_test OWNER neurynex;"`

### Commandes utiles

```bash
docker compose ps                     # état des services
docker compose restart api            # redémarrer l'API
docker compose exec db psql -U neurynex neurynex_pharmacy
docker compose down                   # arrêter (les données restent)
docker compose down -v                # arrêter ET effacer la base
```

## Ce qui fonctionne

- **Socle (phase 0)** : multi-pharmacies isolées par RLS PostgreSQL, comptes, rôles et permissions, JWT, audit, invitations.
- **Référentiels (phase 1)** : médicaments, produits (avec fournisseur habituel et fournisseurs déduits des lots), patients, clients, fournisseurs ; recherche sans accents, suppression logique, import CSV, export Excel/PDF.
- **Stocks et logistique (phase 2)** : entrepôts, zones, emplacements, lots avec péremption, mouvements, inventaires, transferts, réservations, bons de commande, réception.
- **Vente et délivrance (phase 3)** : ordonnances (validation par un pharmacien), délivrance FEFO, caisse (POS) avec annulation, registre des médicaments réglementés (inaltérable), contrôles allergies et interactions, pharmacovigilance, listes de prix avec dates de validité et promotions.
- **Caisse & Finance** : ouverture de caisse avec fonds, vente au comptoir (scan, panier, espèces avec monnaie à rendre, MonCash/NatCash, carte), entrées/sorties d'espèces, clôture avec comptage et écart justifié ; finance avec CA, coût des ventes, marge brute, dépenses par catégorie, résultat net, sessions de caisse, HTG/USD. Les médicaments réglementés ou sur ordonnance ne passent pas par la caisse : ils sont délivrés depuis Ordonnances.
- **Caisse hors ligne, MonCash / NatCash, tickets** (migration 0019, `docs/CAISSE.md`) : la caisse continue de vendre pendant une coupure d'Internet ou de courant (copie de l'application par service worker, catalogue du point de vente sur le poste, ventes gardées dans IndexedDB et transmises seules au retour, sans doublon grâce à un identifiant par vente, points à vérifier signalés : prix, stock, paiement mobile) ; ordonnances et réglementés refusés hors ligne aussi. Paiement MonCash / NatCash par QR code avec confirmation de l'opérateur (mode démo sans identifiants, `MONCASH_*` / `NATCASH_*` dans `.env`). Tickets imprimables 58 / 80 mm ou A4, en-tête et pied configurables, réimpression des derniers tickets.
- **Dépenses & charges d'exploitation** (migration 0020, `docs/DEPENSES.md`, page `/depenses`) : 15 catégories personnalisables avec sous-catégories, saisie multidevise avec justificatifs, circuit brouillon → validation → paiements partiels ou multiples (sortie de caisse automatique si payée en espèces), dépenses récurrentes, échéancier, bénéficiaires, budgets mensuels par catégorie et par site, écarts, prévision, détection d'anomalies, alertes, compte de résultat simplifié et 15 rapports PDF/Excel. Les anciennes dépenses de Finance sont reprises.
- **Prix & promotions** : listes de prix avec période de validité et activation, saisie du prix public (HT, HTG) et de la TCA article par article, marge sur le dernier coût d'achat, filtre « sans prix », coefficient sur coût pour remplir les prix manquants, promotions (pourcentage ou montant) ; prix public et prix promotionnel affichés dans les listes Médicaments et Autres produits.
- **Conformité** : liste des substances réglementées (liste de départ DPM/MT à confirmer avec la liste officielle, verrouillée : aucun déclassement possible ; ajouts locaux avec motif, journal inaltérable), marquage automatique des médicaments concernés (ordonnance exigée, registre tenu), entrées de stock et réceptions inscrites au registre, soldes registre / stock avec régularisation signée par un témoin, export CSV du registre pour l'inspection, score de conformité et contrôles (écarts, médicaments non marqués, sorties sans ordonnance, lots périmés, inventaire, ordonnances en attente, pharmacovigilance, caisses non clôturées). Compte témoin de démo : `pharmacien.demo@example.com` / `demo12345`.
- **WhatsApp AI** : boîte de réception partagée (conversations, réponses de l'équipe, reprise en main), assistant qui renseigne disponibilité, prix TTC et horaires et enregistre réservations, renouvellements et rappels à valider par l'équipe ; mode « brouillons à valider » ; garde-fous codés (urgence → consignes + pharmacien, conseil médical / posologie / substitution / ordonnance → pharmacien) ; webhook Meta WhatsApp Cloud API signé ; simulateur. Assistant Claude (`ANTHROPIC_API_KEY`, modèle `AI_MODEL`) ou, sans clé, moteur de démonstration à règles. Voir `docs/WHATSAPP.md`.
- **Prévision de la demande** (`app/services/ai/forecast.py`) : modèle statistique par article sur 15 mois de ventes (POS + délivrances) : tendance amortie (Holt) sur les totaux hebdomadaires, profil des jours de la semaine, saison annuelle dès 13 mois d'historique, méthode de Croston (SBA) pour les ventes rares ; intervalle à 80 % ; fiabilité mesurée par backtest sur les 4 dernières semaines (WAPE) et comparée à la moyenne simple. Onglet « Prévisions » de Pharmacy AI avec la courbe de chaque article. API : `GET /ai/forecast`, `GET /ai/forecast/{type}/{id}`.
- **Alertes intelligentes** (`app/services/alerts.py`, page Alertes et cloche du menu) : 11 règles (rupture, rupture prévue avant livraison, site sous son seuil min, lot périmé en stock, invendus avant péremption, demande inhabituelle, pic de réglementés, écarts de caisse, annulations, prix sous le coût, caisse non clôturée), analyse toutes les 15 minutes par la boucle de l'API ou le cron, une seule alerte par sujet, résolution automatique quand la condition disparaît, prise en charge avec note, réouverture si l'alerte s'aggrave. Notifications regroupées par e-mail et WhatsApp à partir d'une gravité choisie (simulées sans `SMTP_HOST` / canal démo ; modèle `WHATSAPP_ALERT_TEMPLATE` hors fenêtre de 24 h). Permission `alerts.manage` (admin, pharmacien, gestionnaire de stock).
- **Optimisation des stocks** (`app/services/ai/optimization.py`, page /optimisation) : pour chaque article de chaque site, min (demande prévue pendant le délai fournisseur + stock de sécurité) et max (min + demande jusqu'à la commande suivante), classes ABC (valeur consommée) et XYZ (régularité), statuts rupture / sous le min / surstock / dormant, trésorerie libérable et coût de détention. Un dépôt porte la demande de tout le réseau. « Appliquer les seuils calculés » enregistre les seuils (table `stock_policies`) sans écraser un seuil saisi à la main ; alerte « site sous son seuil min ».
- **Réseau multisite** (`multisite.py`, page /reseau) : comparaison des sites sur 30 jours (CA, marge, stock, couverture, disponibilité) et transferts recommandés : équilibrage (dépôt d'abord, puis surstock, puis stock dormant vers les sites sous leur min) et péremption (lot envoyé là où il se vend avant sa date), lots FEFO valides au moins 30 jours ; création de transferts en brouillon.
- **Rentabilité par pharmacie** (`profitability.py`, page /rentabilite) : compte de résultat par site : CA, coût des ventes, marge brute, pertes, charges du site (dépenses rattachées à un site : nouveau champ « Site concerné » dans Finance), charges communes réparties au prorata du CA ou à parts égales, résultat net, coût de détention du stock, articles qui contribuent le plus et marges faibles.
- **Simulation financière** (`simulation.py`, page /simulation) : projection sur 6 à 36 mois à partir de la moyenne des derniers mois (saisonnalité dès un an d'historique) : volume, prix avec élasticité, coût d'achat, part des achats en USD et taux HTG/USD, croissance, charges, charges nouvelles, investissements, nouvelles activités avec montée en charge ; trésorerie cumulée comparée à la tendance, retour sur investissement, seuil de rentabilité, sensibilité ; scénarios enregistrés.
- **Modèles IA personnalisés** (page /modeles-ia) : réglages du modèle de prévision par pharmacie (réactivité standard / réactif / stable, taux de service 90 à 99 %, période de revue, jours de semaine, saison annuelle, seuil des ventes rares, coût de détention, périodes à ignorer comme une fermeture ou un « peyi lòk ») testés sur les 4 dernières semaines avant enregistrement ; réglages par article (débit manuel, moyenne simple, coefficient daté pour une campagne ou une épidémie). Migration 0018.
- **Pharmacy AI** : suggestions de réapprovisionnement (prévision sur le délai fournisseur + 14 jours, stock de sécurité à 95 %, stock, commandes en cours) avec création de bons de commande **brouillons** ; lots à risque de péremption (écoulement FEFO) ; anomalies (pics de sorties de réglementés, écarts de caisse, annulations, prix sous le coût) ; copilote de gestion en lecture seule (Claude avec outils, ou moteur de démonstration sans clé). Aucune action sans validation de l'équipe.
- **Rapports** : moteur de rapports générique (`app/services/reports/`) : catalogue déclaratif, aperçu à l'écran, génération en PDF, Excel, CSV (séparateur ;) ou JSON, fichiers archivés dans `report_executions` avec l'historique et journalisés dans l'audit. 23 rapports disponibles, dont : ventes journalières, Z de caisse (X provisoire si la caisse est ouverte, cadre de signatures), ruptures, péremptions, chiffre d'affaires et résultat, valorisation du stock (aussi à une date passée, par entrepôt et par classe ATC, rotation), registre des réglementés, synthèse de direction, performance du réseau, prévisions Pharmacy AI, journal d'audit. 12 autres ajoutés le 2026-12-20 (`app/services/reports/extra.py`) : délivrance d'ordonnances, activité WhatsApp, achats et fournisseurs, transferts entre établissements, écarts d'inventaire, croissance et tendances, pharmacovigilance, sécurité médicamenteuse, rappel de lot (paramètre « lot », patients à contacter), destructions, export des données d'un patient (paramètre « patient ») et intégrité des registres (10 contrôles : immuabilité, RLS, soldes du registre, délivrances réglementées inscrites, stock, totaux, encaissements, ordonnances, témoins). Les rapports sur un lot ou un patient se lancent à la demande (non planifiables) et exigent `compliance.read`. Ajouter un rapport = une fonction de calcul + une déclaration dans `catalog.py`. API : `GET /reports`, `POST /reports/{code}/preview`, `POST /reports/{code}/run`, `GET /reports/{code}/history`, `GET /reports/executions`, `GET /reports/executions/{id}/download`.
- **Rapports planifiés** : depuis un rapport, « Planifier l'envoi… » : chaque jour, chaque semaine ou chaque mois à l'heure d'Haïti, période relative (jour même, veille, semaine ou mois précédent…), format, destinataires e-mail et WhatsApp. Le rapport est calculé au moment de l'envoi avec les droits de la personne qui l'a planifié, archivé dans l'historique, et chaque envoi est tracé (envoyé, simulé, échec avec motif). Boucle intégrée à l'API (`SCHEDULER_ENABLED`) ou cron (`python -m scripts.run_due_reports`). Sans `SMTP_HOST`, les e-mails sont simulés ; WhatsApp passe par le canal Meta configuré (modèle `WHATSAPP_REPORT_TEMPLATE` nécessaire hors fenêtre de 24 h). Permission `reports.schedule` (admin, pharmacien).
- **Tableau de bord** : ventes du jour, valeur du stock, marge brute, ruptures, péremptions, alertes, graphiques ; FR/EN ; HTG/USD au taux du jour.

L'IA n'autorise jamais seule une délivrance de médicament réglementé, ne modifie pas une ordonnance et ne recommande aucune substitution sans validation professionnelle.

## Corrections apportées au code d'origine

- Migration 0008 terminée (droits et `downgrade`), migration 0003 corrigée (`f_unaccent` IMMUTABLE, identifiant de révision trop long).
- Colonnes `Mapped[object]` sans type (l'API ne démarrait pas).
- **Isolation entre pharmacies** : le propriétaire de la base contournait la RLS ; migration 0010 et rôle `neurynex_app` appliqué à chaque transaction.
- `tenant_id` rempli automatiquement, import CSV qui n'efface plus les lignes valides en cas d'erreur, exports Excel et journaux d'audit avec UUID, routers manquants (produits, patients, clients, fournisseurs).
- Promotions et dates de validité des listes de prix désormais appliquées (calculées à l'heure d'Haïti).
- 73 tests backend au vert à la reconstruction (125 aujourd'hui) (dont 6 nouveaux pour la phase 3), lint propre, build Next.js réussi, 21 pages vérifiées dans le navigateur.

## Reste à faire

- Formulaires de saisie des autres pages de la phase 3. Caisse : faire valider l'intégration NatCash par Natcom, identifiants marchands MonCash / NatCash réels.
- Rapports : configurer un vrai serveur SMTP et un modèle WhatsApp approuvé pour les envois, stockage objet (S3/MinIO) et rétention 7 ans, rapports « prévus » du catalogue (délivrance, WhatsApp, achats, transferts, inventaires, tendances, pharmacovigilance, sécurité, rappel de lot, destructions, export patient, intégrité). Compte de résultat comptable, trésorerie par compte, grand livre et export FEC demandent d'abord un module comptable.
- Modules suivants : commandes en ligne, BI. WhatsApp : branchement Twilio si choisi, messages modèles (hors fenêtre de 24 h).
- Conformité : confronter la liste de départ à la liste officielle DPM/MT ; les ajustements d'inventaire ne passent pas encore par le registre (ils apparaissent comme écarts à régulariser).
- Interface FR / EN : textes en français dans le code, traduction anglaise dans `apps/web/src/lib/i18n/en_*.ts` (clé = texte français). Textes produits par le serveur (alertes, observations, rapports PDF/Excel/CSV, catégories, erreurs) : traduits selon l'en-tête Accept-Language par `apps/api/app/core/i18n.py` avec le dictionnaire `apps/api/app/i18n/en_*.py`. Les données saisies (noms d'articles, descriptions) restent telles quelles ; l'assistant WhatsApp répond dans la langue du client.
- Mode production (images Docker optimisées, secrets réels : changer `JWT_SECRET`).
