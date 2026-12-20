"""Exécute les rapports planifiés arrivés à échéance et réévalue les alertes, puis s'arrête.

À lancer par cron si la boucle intégrée à l'API est désactivée (SCHEDULER_ENABLED=false) :
    */5 * * * *  docker compose exec -T api python -m scripts.run_due_reports
"""
from app.services.alerts import evaluate_all_tenants
from app.services.reports.scheduling import process_due

if __name__ == "__main__":
    n = process_due()
    print(f"{n} rapport(s) planifié(s) exécuté(s)")
    print(f"{evaluate_all_tenants()} pharmacie(s) : alertes réévaluées")
