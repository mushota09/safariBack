"""Notifications et mot de passe oublié."""
import re

import pytest

from tests.conftest import auth

pytestmark = pytest.mark.asyncio


async def test_annulation_d_un_depart_previent_les_passagers(client, world):
    admin_a, client_h = auth(world["users"]["admin_a"]), auth(world["users"]["client"])
    voyage = (await client.post("/admin/voyages", json={
        "bateau_id": world["bateau_a"], "port_depart_id": world["port_1"], "port_arrivee_id": world["port_2"],
        "date_depart_programme": "2027-05-01T08:00:00+00:00", "date_arrivee_programmee": "2027-05-01T13:00:00+00:00", "prix_base": 30,
    }, headers=admin_a)).json()[0]
    resa = await client.post("/reservations", json={"voyage_id": voyage["id"], "type_reservation": "passager", "nombre_passagers": 1}, headers=client_h)
    assert resa.status_code == 200, resa.text

    assert (await client.get("/notifications/non-lues", headers=client_h)).json()["non_lues"] == 0
    r = await client.put(f"/admin/voyages/{voyage['id']}", json={"statut": "annule", "annulation_motif": "Tempête"}, headers=admin_a)
    assert r.status_code == 200

    data = (await client.get("/notifications", headers=client_h)).json()
    assert data["non_lues"] == 1
    notif = data["items"][0]
    assert notif["type"] == "voyage" and "Tempête" in notif["message"]
    assert notif["lien"] == f"/reservation-details/{resa.json()['id']}"

    # Personne d'autre ne peut la lire ni la marquer.
    assert (await client.post(f"/notifications/{notif['id']}/lue", headers=admin_a)).status_code == 404
    assert (await client.post(f"/notifications/{notif['id']}/lue", headers=client_h)).json()["lu"] is True
    assert (await client.get("/notifications/non-lues", headers=client_h)).json()["non_lues"] == 0
    assert (await client.delete(f"/notifications/{notif['id']}", headers=client_h)).status_code == 204
    assert (await client.get("/notifications", headers=client_h)).json()["total"] == 0


async def test_mot_de_passe_oublie_lien_unique(client, world, capsys):
    r = await client.post("/auth/forgot-password", json={"email": "client@safari-test.com"})
    assert r.status_code == 202
    lien = re.search(r"reset-password\?token=(\S+)", capsys.readouterr().out)
    assert lien, "le lien doit apparaître dans les journaux sans SMTP"
    token = lien.group(1)

    # Adresse inconnue : même réponse.
    assert (await client.post("/auth/forgot-password", json={"email": "inconnu@safari-test.com"})).status_code == 202

    ok = await client.post("/auth/reset-password", json={"token": token, "new_password": "nouveau-solide"})
    assert ok.status_code == 200, ok.text
    # Lien à usage unique.
    assert (await client.post("/auth/reset-password", json={"token": token, "new_password": "encore-autre"})).status_code == 400
    login = await client.post("/auth/login", json={"username": "client@safari-test.com", "password": "nouveau-solide"})
    assert login.status_code == 200

    # Une notification de sécurité est créée.
    notifs = (await client.get("/notifications", headers=auth(world["users"]["client"]))).json()
    assert notifs["items"][0]["type"] == "compte"


async def test_lien_genere_par_un_admin(client, world):
    admin_a = auth(world["users"]["admin_a"])
    agent = (await client.post("/admin/agents", json={"email": "agent.x@safari-test.com", "nom_complet": "Agent X", "password": "agent-solide"}, headers=admin_a)).json()
    r = await client.post(f"/admin/utilisateurs/{agent['id']}/reset-link", headers=admin_a)
    assert r.status_code == 200 and "reset-password?token=" in r.json()["lien"]
    # Pas pour un compte d'une autre compagnie ni pour un client.
    assert (await client.post(f"/admin/utilisateurs/{agent['id']}/reset-link", headers=auth(world["users"]["admin_b"]))).status_code == 404
    assert (await client.post(f"/admin/utilisateurs/{world['users']['client']}/reset-link", headers=admin_a)).status_code == 404
    # Le super admin peut pour tout compte.
    assert (await client.post(f"/admin/utilisateurs/{world['users']['client']}/reset-link", headers=auth(world["users"]["super"]))).status_code == 200
