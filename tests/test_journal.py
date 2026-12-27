"""Journal d'activité : écritures tracées, lecture cloisonnée."""
import pytest

from tests.conftest import auth

pytestmark = pytest.mark.asyncio


async def test_actions_tracees_et_lecture_par_compagnie(client, world):
    admin_a, admin_b, sup = auth(world["users"]["admin_a"]), auth(world["users"]["admin_b"]), auth(world["users"]["super"])

    # Une création de route par l'admin A, un accès refusé pour un client.
    r = await client.post("/admin/routes", json={"port_depart_id": world["port_1"], "port_arrivee_id": world["port_2"], "prix_base": 30}, headers=admin_a)
    assert r.status_code == 201
    await client.post("/admin/routes", json={"port_depart_id": world["port_1"], "port_arrivee_id": world["port_2"], "prix_base": 30}, headers=auth(world["users"]["client"]))
    # Une erreur de saisie n'est pas tracée.
    await client.post("/admin/routes", json={"port_depart_id": world["port_1"], "port_arrivee_id": world["port_1"], "prix_base": 30}, headers=admin_a)

    # Connexion échouée tracée.
    await client.post("/auth/login", json={"username": "admin.a@safari-test.com", "password": "mauvais"})

    journal_a = (await client.get("/admin/journal", headers=admin_a)).json()
    actions_a = [i["action"] for i in journal_a["items"]]
    assert actions_a == ["Création de route"]
    assert journal_a["items"][0]["utilisateur_email"] == "admin.a@safari-test.com"

    # L'admin B ne voit pas les actions de A.
    assert (await client.get("/admin/journal", headers=admin_b)).json()["total"] == 0

    # Le super admin voit tout, y compris l'accès refusé et la connexion échouée.
    tout = (await client.get("/admin/journal", headers=sup)).json()
    actions = [i["action"] for i in tout["items"]]
    assert "Échec de connexion" in actions
    assert any(a.startswith("Accès refusé") for a in actions)
    assert len(actions) == 3

    # Filtres par niveau et par texte.
    warnings = (await client.get("/admin/journal", params={"niveau": "WARNING"}, headers=sup)).json()
    assert warnings["total"] == 2
    found = (await client.get("/admin/journal", params={"q": "route"}, headers=sup)).json()
    assert found["total"] >= 1

    # Un client ne lit pas le journal.
    assert (await client.get("/admin/journal", headers=auth(world["users"]["client"]))).status_code == 403
