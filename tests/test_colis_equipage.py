import pytest

from tests.conftest import auth

pytestmark = pytest.mark.asyncio


def colis_payload(world, **extra):
    return {
        "expediteur_nom": "Jean Kabila",
        "expediteur_telephone": "+243990000001",
        "destinataire_nom": "Marie Uvira",
        "destinataire_telephone": "+243990000002",
        "description": "Carton de pièces",
        "poids_kg": "12.5",
        "prix": "15",
        "port_depart_id": world["port_1"],
        "port_arrivee_id": world["port_2"],
        **extra,
    }


async def test_colis_suivi_public_sans_donnees_personnelles(client, world):
    r = await client.post("/admin/colis", json=colis_payload(world), headers=auth(world["users"]["admin_a"]))
    assert r.status_code == 201, r.text
    code = r.json()["code_suivi"]
    assert code.startswith("COL-")

    suivi = await client.get(f"/colis/suivi/{code.lower()}")
    assert suivi.status_code == 200
    body = suivi.json()
    assert body["statut"] == "enregistre"
    assert body["port_depart_nom"] == "Port de Kalemie"
    texte = suivi.text
    assert "Kabila" not in texte and "+24399" not in texte

    assert (await client.get("/colis/suivi/COL-INCONNU")).status_code == 404


async def test_colis_livre_date_de_livraison(client, world):
    r = await client.post("/admin/colis", json=colis_payload(world), headers=auth(world["users"]["admin_a"]))
    cid = r.json()["id"]
    for statut in ("en_transit", "arrive", "livre"):
        u = await client.put(f"/admin/colis/{cid}", json={"statut": statut}, headers=auth(world["users"]["admin_a"]))
        assert u.status_code == 200, u.text
    assert u.json()["date_livraison"] is not None
    # un colis expédié ne se supprime plus
    d = await client.delete(f"/admin/colis/{cid}", headers=auth(world["users"]["admin_a"]))
    assert d.status_code == 409


async def test_colis_cloisonne_par_compagnie(client, world):
    r = await client.post("/admin/colis", json=colis_payload(world), headers=auth(world["users"]["admin_a"]))
    cid = r.json()["id"]
    assert (await client.get("/admin/colis", headers=auth(world["users"]["admin_b"]))).json()["total"] == 0
    assert (await client.put(f"/admin/colis/{cid}", json={"statut": "annule"}, headers=auth(world["users"]["admin_b"]))).status_code == 404
    assert (await client.get("/admin/colis", headers=auth(world["users"]["super"]))).json()["total"] == 1


async def test_equipage_bateau_de_la_compagnie_uniquement(client, world):
    ok = await client.post(
        "/admin/equipage",
        json={"nom_complet": "Capitaine Amani", "poste": "capitaine", "bateau_id": world["bateau_a"], "date_expiration_licence": "2027-06-30"},
        headers=auth(world["users"]["admin_a"]),
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["bateau_nom"] == "Mwami"

    ko = await client.post(
        "/admin/equipage",
        json={"nom_complet": "Matelot Baraka", "bateau_id": world["bateau_b"]},
        headers=auth(world["users"]["admin_a"]),
    )
    assert ko.status_code == 422

    liste_b = await client.get("/admin/equipage", headers=auth(world["users"]["admin_b"]))
    assert liste_b.json()["total"] == 0
