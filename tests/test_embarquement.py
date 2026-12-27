from datetime import datetime, timedelta, timezone

import pytest

from app.models import ProgrammeVoyage, Reservation, StatutReservation, Ticket, TypeReservation
from tests.conftest import auth

pytestmark = pytest.mark.asyncio


async def billet(session_maker, world, compagnie: str, numero: str) -> str:
    """Crée un départ, une réservation confirmée et son billet pour la compagnie donnée."""
    cid = world[f"compagnie_{compagnie}"]
    async with session_maker() as db:
        depart = datetime.now(timezone.utc) + timedelta(hours=3)
        v = ProgrammeVoyage(
            bateau_id=world[f"bateau_{compagnie}"],
            compagnie_id=cid,
            port_depart_id=world["port_1"],
            port_arrivee_id=world["port_2"],
            date_depart_programme=depart,
            date_arrivee_programmee=depart + timedelta(hours=8),
            prix_base=40,
            places_disponibles_passagers=50,
            places_disponibles_vehicules=0,
        )
        db.add(v)
        await db.flush()
        r = Reservation(
            reference_reservation=f"RES-{numero}",
            utilisateur_id=world["users"]["client"],
            voyage_id=v.id,
            type_reservation=TypeReservation.passager,
            montant_total=40,
            statut_reservation=StatutReservation.confirme,
        )
        db.add(r)
        await db.flush()
        db.add(Ticket(reservation_id=r.id, numero_ticket=numero))
        await db.commit()
    return numero


async def agent_de(client, world, compagnie: str) -> dict:
    admin = world["users"][f"admin_{compagnie}"]
    email = f"agent.{compagnie}@safari-test.com"
    await client.post("/admin/agents", json={"email": email, "nom_complet": "Agent", "password": "agent-solide"}, headers=auth(admin))
    login = await client.post("/auth/login", json={"username": email, "password": "agent-solide"})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def test_agent_verifie_un_billet_de_sa_compagnie(client, world, session_maker):
    numero = await billet(session_maker, world, "a", "TKT-A-001")
    headers = await agent_de(client, world, "a")
    r = await client.post("/embarquement/verify", json={"code": numero}, headers=headers)
    assert r.status_code == 200, r.text


async def test_agent_refuse_un_billet_d_une_autre_compagnie(client, world, session_maker):
    numero = await billet(session_maker, world, "b", "TKT-B-001")
    headers = await agent_de(client, world, "a")
    for path in ("/embarquement/verify", "/embarquement/scan"):
        r = await client.post(path, json={"code": numero}, headers=headers)
        assert r.status_code == 403, (path, r.text)
        assert "autre compagnie" in r.json()["detail"]


async def test_super_admin_verifie_tous_les_billets(client, world, session_maker):
    numero = await billet(session_maker, world, "b", "TKT-B-002")
    r = await client.post("/embarquement/verify", json={"code": numero}, headers=auth(world["users"]["super"]))
    assert r.status_code == 200, r.text


async def test_client_ne_peut_pas_scanner(client, world, session_maker):
    numero = await billet(session_maker, world, "a", "TKT-A-002")
    r = await client.post("/embarquement/scan", json={"code": numero}, headers=auth(world["users"]["client"]))
    assert r.status_code == 403
