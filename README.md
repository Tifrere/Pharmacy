# NEURYNEX Pharmacy

Plateforme autonome de gestion et d'intelligence pour pharmacies, développée par CARIBEXA.
Pilote en Haïti (montants en HTG avec affichage USD au taux du jour, interface en français et en Kreyòl).

Stack : FastAPI + SQLAlchemy 2 + PostgreSQL (multi-tenant avec RLS), Next.js 14 / TypeScript / Tailwind.

## Contenu actuel

Ce dépôt contient pour l'instant le **bloc tableau de bord** (`apps/api` et `apps/web`), à poser sur le code des phases 0 à 3.
Le guide d'intégration et les captures sont dans [`docs/dashboard/`](docs/dashboard/INTEGRATION.md).

Les phases 0 à 3 (socle, référentiels, stock et logistique, vente et délivrance) seront ajoutées ensuite.
