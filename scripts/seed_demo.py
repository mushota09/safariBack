"""Ajoute les données de démonstration : ``python -m scripts.seed_demo``.

Idempotent, ne supprime rien. Voir app/demo_seed.py.
"""
import asyncio

from dotenv import load_dotenv

load_dotenv()

from app.demo_seed import run_demo_seed  # noqa: E402

if __name__ == "__main__":
    asyncio.run(run_demo_seed())
