"""Données de démonstration : cohérentes, idempotentes, sans toucher au reste."""
import pytest
from sqlalchemy import func, select

from app.demo_seed import seed_demo
from app.models import (
    Colis, CompagnieBateau, Paiement, ProgrammeVoyage, Reservation, Ticket, Utilisateur,
)
from app.models.utilisateur import RoleUtilisateur
from app.modules.auth.service import auth_service
from app.services.ticket_signing import verify_qr


async def _count(db, model):
    return await db.scalar(select(func.count()).select_from(model))


@pytest.mark.asyncio
async def test_seed_demo_coherent_et_idempotent(session_maker, monkeypatch):
    monkeypatch.delenv("DEMO_ACCOUNTS_PASSWORD", raising=False)
    async with session_maker() as db:
        admin = Utilisateur(username="root", email="root@exemple.org", hashed_password="x",
                            role=RoleUtilisateur.super_admin, is_superuser=True)
        db.add(admin)
        await db.commit()

    async with session_maker() as db:
        first = await seed_demo(db)
    assert first["compagnies"] == 4 and first["reservations"] > 100

    async with session_maker() as db:
        counts = {m.__name__: await _count(db, m) for m in (CompagnieBateau, ProgrammeVoyage, Reservation, Colis, Utilisateur)}
        assert counts["Reservation"] == await _count(db, Paiement)
        # Billets signés et vérifiables
        ticket = (await db.execute(select(Ticket).limit(1))).scalar_one()
        assert verify_qr(ticket.qr_code)["reservation_id"] == ticket.reservation_id
        # Places vendues jamais au-delà de la capacité
        over = await db.scalar(select(func.count()).select_from(ProgrammeVoyage).where(
            ProgrammeVoyage.places_vendues_passagers > ProgrammeVoyage.places_disponibles_passagers))
        assert over == 0
        # Le super admin d'origine est intact
        root = (await db.execute(select(Utilisateur).where(Utilisateur.email == "root@exemple.org"))).scalar_one()
        assert root.hashed_password == "x" and root.role == RoleUtilisateur.super_admin

    async with session_maker() as db:
        second = await seed_demo(db)
    assert second["activite"] == "déjà présente"
    async with session_maker() as db:
        again = {m.__name__: await _count(db, m) for m in (CompagnieBateau, ProgrammeVoyage, Reservation, Colis, Utilisateur)}
    assert again == counts


@pytest.mark.asyncio
async def test_seed_demo_mot_de_passe_optionnel(session_maker, monkeypatch):
    secret = "mot-de-passe-demo-test-0001"
    monkeypatch.setenv("DEMO_ACCOUNTS_PASSWORD", secret)
    async with session_maker() as db:
        await seed_demo(db)
    async with session_maker() as db:
        user = (await db.execute(select(Utilisateur).where(Utilisateur.email == "admin.tgx@demo.safari.app"))).scalar_one()
        assert auth_service.verify_password(secret, user.hashed_password)
        assert user.role == RoleUtilisateur.admin_compagnie and user.compagnie_id
