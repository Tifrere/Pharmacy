# NEURYNEX Pharmacy : tableau de bord (bloc exécutable)

Ce dossier se pose sur le dépôt existant (phases 0 à 3). Les fichiers sont rangés comme dans le monorepo : copiez `apps/` par-dessus le vôtre, puis appliquez les 4 petites modifications de la section 2.

Captures avec les données de démonstration : `docs/dashboard/tableau-de-bord-fr-htg.jpg` et `docs/dashboard/tableau-de-bord-kreyol-usd.jpg`.

## 1. Ce qui est livré

| Fichier | Rôle |
|---|---|
| `apps/api/app/services/dashboard_service.py` | Tous les calculs : KPI, séries journalières, activité horaire, top produits, encaissements, péremptions, sites, ordonnances, commandes |
| `apps/api/app/api/v1/dashboard.py` | **Remplacement.** `GET /dashboard/overview`, `GET /dashboard/kpis` (ancien format, désormais 100 % réel), `GET/PUT /dashboard/exchange-rate` |
| `apps/api/app/schemas/dashboard.py` | Schémas Pydantic (documentés dans OpenAPI) |
| `apps/api/app/models/exchange_rate.py` | Taux du jour HTG/USD, un par jour et par pharmacie |
| `apps/api/alembic/versions/0009_dashboard_exchange_rates.py` | Table `exchange_rates` + RLS + 3 index de lecture |
| `apps/api/app/models/prescription.py`, `dispensing.py` | **Correctifs de la phase 3** (voir section 4) |
| `apps/api/app/services/seed_dashboard_demo.py` | 90 jours de données de démo en gourdes (officine + dépôt) |
| `apps/api/tests/test_dashboard.py` | 7 tests |
| `apps/web/src/app/(app)/dashboard/page.tsx` | **Remplacement.** Chargement, actualisation toutes les 60 s, préférences |
| `apps/web/src/components/dashboard/*` | Vue, cartes KPI, graphiques SVG (sans dépendance), alertes, listes |
| `apps/web/src/lib/dashboard/*` | Types, formats HTG/USD, textes FR et Kreyòl |
| `apps/web/tailwind.config.ts` | **Remplacement.** Ajoute les couleurs `nx-*` de la maquette futuriste |

### Ce que montre le tableau de bord
- **6 KPI** : ventes du jour (vs hier à la même heure, nombre de tickets, panier moyen), chiffre d'affaires de la période (vs période précédente), marge brute, valeur du stock, ordonnances du jour (+ sorties réglementées), articles sous le seuil.
- **Évolution des ventes** sur 7, 30 ou 90 jours : chiffre d'affaires, tickets ou marge, avec info-bulle et vue tableau.
- **Alertes classées par gravité** et cliquables : lots périmés encore en stock, sorties réglementées sans contresignature, articles sous le seuil, péremptions à 30 jours, ordonnances à traiter, commandes en attente.
- Activité de la journée par heure, ordonnances ouvertes, meilleures ventes, encaissements par mode (espèces, MonCash/NatCash, carte, assurance), péremptions à 60 jours, tableau des officines et dépôts (cliquer une ligne filtre tout le tableau de bord).
- **HTG / USD** : les montants restent stockés en gourdes ; le dollar est calculé au taux du jour, saisi dans l'en-tête (1 $ = N HTG). Sans saisie, le taux par défaut de la config est utilisé et l'écran l'indique.
- **FR / Kreyòl** : bascule dans l'en-tête, mémorisée dans le navigateur. La traduction créole est une traduction de travail : faites-la relire par l'équipe pilote.

### Règles de calcul
- Jours et heures = heure d'Haïti (`America/Port-au-Prince`).
- Chiffre d'affaires = ventes POS terminées (TTC, annulées exclues) + délivrances sur ordonnance (part assurance comprise).
- Marge brute = (CA HT des lignes − coût des lots vendus) ÷ CA HT des lignes.
- Chaque requête filtre sur `tenant_id` en plus de la RLS PostgreSQL.

## 2. Modifications à faire à la main

**a. `apps/api/app/core/config.py`** : ajouter dans `Settings`
```python
    PHARMACY_TIMEZONE: str = "America/Port-au-Prince"
    BASE_CURRENCY: str = "HTG"
    DEFAULT_HTG_PER_USD: float = 131.0
```

**b. `apps/api/app/core/permissions.py`** : ajouter `"exchange_rates.write"` au `Literal Permission` et aux rôles `admin` et `pharmacist`.

**c. `apps/api/app/models/__init__.py`** : ajouter
```python
from app.models.exchange_rate import ExchangeRate  # noqa: F401
```

**d. `apps/api/tests/conftest.py`** : ajouter une seconde pharmacie pour le test d'isolation
```python
@pytest.fixture()
def registered_other(client):
    slug = f"pharma-{uuid.uuid4().hex[:8]}"
    payload = {
        "tenant_name": f"Pharmacie {slug}", "tenant_slug": slug,
        "admin_email": f"admin-{slug}@example.com",
        "admin_password": "StrongPass1!", "admin_full_name": "Admin Autre",
    }
    r = client.post("/api/v1/auth/register-tenant", json=payload)
    assert r.status_code == 201, r.text
    tokens = r.json()
    return payload, tokens, {"Authorization": f"Bearer {tokens['access_token']}"}
```

Liens de l'`AppShell` : les alertes pointent vers `/reports/expiring`, `/reports/stockouts`, `/prescriptions`, `/purchase-orders` et `/controlled`. Les deux derniers n'existent pas encore côté front : les liens mèneront à une 404 tant que ces pages ne sont pas faites.

## 3. Lancer

```bash
docker compose -f infra/docker/docker-compose.yml up -d --build
docker compose -f infra/docker/docker-compose.yml exec api alembic upgrade head
# Données de démo sur un tenant vide (dev uniquement)
docker compose -f infra/docker/docker-compose.yml exec api python -m app.services.seed_dashboard_demo <slug-du-tenant>
docker compose -f infra/docker/docker-compose.yml exec api pytest -q tests/test_dashboard.py
```
Puis ouvrir http://localhost:3000/dashboard.

## 4. À savoir avant d'intégrer

1. **Deux bugs de la phase 3 corrigés.** Dans `prescription.py` (`validated_at`) et `dispensing.py` (`expiry_date`), les colonnes étaient déclarées `Mapped[object | None] = mapped_column(nullable=True)`. SQLAlchemy refuse ce type et l'API ne démarre pas. Les fichiers livrés utilisent `DateTime(timezone=True)` et `Date`, comme la migration 0008.
2. **Migration 0008 incomplète dans le document.** Le texte de la phase 3 s'arrête au milieu de `0008_sales_dispensing.py`. La 0009 en dépend : terminez la 0008 avant `alembic upgrade head`.
3. **Comment ça a été vérifié.** Les modèles des phases 0 à 3 ont été extraits du document et montés sur un vrai PostgreSQL 16 : les 7 tests passent (chiffres exacts, filtre par dépôt, ancien format `/kpis`, taux du jour, isolation entre pharmacies, jeu de démo sur 90 jours), et la migration 0009 passe montée, descente, remontée. Le front compile (`next build`) avec la configuration du projet. Le dépôt complet n'a pas été lancé de bout en bout, car il n'existe que sous forme de document.
4. **Performance.** Avec les 90 jours de données de démo, `/overview` répond en moins de 0,1 s sur le PostgreSQL de test.
