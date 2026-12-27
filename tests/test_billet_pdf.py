"""Billet PDF : client propriétaire et guichet de la compagnie."""
from datetime import datetime, timedelta, timezone

import pytest

from app.models import Passager, ProgrammeVoyage, Reservation, StatutReservation, Ticket, TypeReservation
from tests.conftest import auth

pytestmark = pytest.mark.asyncio


async def _reservation(session_maker, world, avec_billet=True) -> int:
    async with session_maker() as db:
        depart = datetime.now(timezone.utc) + timedelta(days=2)
        v = ProgrammeVoyage(
            bateau_id=world["bateau_a"], compagnie_id=world["compagnie_a"],
            port_depart_id=world["port_1"], port_arrivee_id=world["port_2"],
            date_depart_programme=depart, date_arrivee_programmee=depart + timedelta(hours=6),
            prix_base=40, places_disponibles_passagers=50, places_disponibles_vehicules=0,
        )
        db.add(v)
        await db.flush()
        r = Reservation(
            reference_reservation="RES-PDF0001", utilisateur_id=world["users"]["client"], voyage_id=v.id,
            type_reservation=TypeReservation.passager, montant_total=80, nombre_passagers=2,
            statut_reservation=StatutReservation.confirme if avec_billet else StatutReservation.en_attente,
        )
        db.add(r)
        await db.flush()
        if avec_billet:
            db.add(Ticket(reservation_id=r.id, numero_ticket="TKT-PDF-1", qr_payload="SAFARI|RES-PDF0001|signature"))
            for i, nom in enumerate(["Amani Kalala", "Neema Bahati"]):
                db.add(Passager(reservation_id=r.id, nom_complet=nom, numero_ticket=f"PAX-PDF-{i}", qr_payload=f"PAX|{i}", qr_signature="x" * 10))
        await db.commit()
        return r.id


async def test_client_telecharge_son_billet(client, world, session_maker):
    rid = await _reservation(session_maker, world)
    r = await client.get(f"/reservations/{rid}/billet.pdf", headers=auth(world["users"]["client"]))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert "billet-RES-PDF0001.pdf" in r.headers["content-disposition"]
    # Un autre compte ne peut pas.
    assert (await client.get(f"/reservations/{rid}/billet.pdf", headers=auth(world["users"]["admin_b"]))).status_code == 404


async def test_guichet_reimprime_dans_sa_compagnie(client, world, session_maker):
    rid = await _reservation(session_maker, world)
    assert (await client.get(f"/admin/reservations/{rid}/billet.pdf", headers=auth(world["users"]["admin_a"]))).status_code == 200
    assert (await client.get(f"/admin/reservations/{rid}/billet.pdf", headers=auth(world["users"]["admin_b"]))).status_code == 404


async def test_pas_de_billet_avant_paiement(client, world, session_maker):
    rid = await _reservation(session_maker, world, avec_billet=False)
    assert (await client.get(f"/reservations/{rid}/billet.pdf", headers=auth(world["users"]["client"]))).status_code == 404
