# Dépenses & charges d'exploitation

Module autonome (menu Caisse & finance › Dépenses & charges, page `/depenses`). Migration `0020_expenses`.

## Règle comptable

Les achats de stock ne sont **pas** des charges d'exploitation : ils entrent en stock et deviennent une charge
au moment de la vente (coût des marchandises vendues, IAS 2). Le compte de résultat simplifié calcule :

    CA net − coût des marchandises vendues = marge brute
    marge brute − charges d'exploitation = résultat d'exploitation

Une dépense compte comme charge dès qu'elle est **validée** (statuts validée, partiellement payée, payée),
à sa date de dépense, payée ou non. Les brouillons, dépenses à valider et annulées ne comptent pas.

## Cycle d'une dépense

brouillon → (soumettre) → à valider si le montant dépasse le seuil de validation → validée → partiellement payée → payée.
Une dépense validée peut être annulée tant qu'aucun paiement n'existe. Un refus la renvoie en brouillon avec le motif.

- Montants enregistrés en HTG ; le montant d'origine, la devise et le taux sont conservés (USD au taux du jour par défaut,
  autres devises : taux obligatoire).
- Paiement « depuis la caisse » : mode espèces obligatoire, crée une sortie d'espèces dans la session ouverte.
- MonCash / NatCash sont des modes de paiement enregistrés ; le transfert se fait dans l'application de l'opérateur.
- Justificatifs : PDF ou image, 8 Mo maximum, stockés en base.
- Historique : chaque action est journalisée (journal d'audit).

## Permissions

| Permission | Rôle par défaut | Droit |
|---|---|---|
| expenses.read | admin, pharmacien, auditeur | consulter |
| expenses.write | admin, pharmacien | saisir, soumettre, payer, joindre |
| expenses.approve | admin | valider, refuser, supprimer un paiement |
| expenses.manage | admin | budgets, récurrences, catégories, réglages |

## Budgets, prévision, anomalies

- Budget par catégorie et par mois, global ou par site ; copie d'une année sur l'autre avec un pourcentage
  (à partir des dépenses réelles si l'année précédente n'a pas de budget).
- Prévision : occurrences récurrentes connues + part variable (moyenne pondérée 3 et 6 mois, saisonnalité si 13 mois d'historique).
- Anomalies : montant inhabituel (> 3 × la médiane de la catégorie), doublon possible (même bénéficiaire et montant à 3 jours),
  hausse d'une catégorie, justificatif manquant au-delà du seuil.
- Alertes (page Alertes) : budget atteint ou dépassé, échéances en retard, anomalies.

## Rapports

15 rapports dans la catégorie « Dépenses & charges » : journalier, hebdomadaire, mensuel, annuel, par catégorie,
par bénéficiaire, par site, fixes et variables, payées et impayées, échéancier, par mode de paiement,
budget et réalisations, récurrentes, prévisions, compte de résultat et rentabilité.

## Pas encore fait

- Saisie des dépenses hors ligne (seule la caisse fonctionne hors ligne).
- Répartition des fonctions par abonnement (Starter / Pro / Business) : proposition à valider.
