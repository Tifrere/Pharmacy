"""Script CLI : python -m scripts.seed_demo

Usage :
    python -m scripts.seed_demo                 # crée le tenant "demo"
    python -m scripts.seed_demo --slug demo2    # slug custom
"""
import argparse
import sys

from app.core.db import SessionLocal
from app.services.seed import seed_demo, seed_demo_second, seed_stock_demo
from app.services.seed_dashboard_demo import seed_dashboard_demo  # noqa: F401


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--slug", default="demo")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        print(seed_demo(db, tenant_slug=args.slug))
        print(seed_stock_demo(db, tenant_slug=args.slug))
        print(seed_demo_second(db))
    finally:
        db.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
