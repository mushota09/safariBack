"""Routes et départs programmés depuis le back-office."""
import pytest

from tests.conftest import auth


def _route(world, **extra):
    data = {"port_depart_id": world["port_1"], "port_arrivee_id": world["port_2"], "prix_base": 40, "duree_estimative": 300}
    data.update(extra)
    return data


@pytest.mark.asyncio
async def test_route_crud_et_cloisonnement(client, world):
    admin_a, admin_b = auth(world["users"]["admin_a"]), auth(world["users"]["admin_b"])
    r = await client.post("/admin/routes", json=_route(world), headers=admin_a)
    assert r.status_code == 201, r.text
    route = r.json()
    assert route["compagnie_id"] == world["compagnie_a"]
    assert route["port_depart_nom"] == "Port de Kalemie"

    # Doublon refusé, ports identiques refusés.
    assert (await client.post("/admin/routes", json=_route(world), headers=admin_a)).status_code == 409
    same = _route(world, port_arrivee_id=world["port_1"])
    assert (await client.post("/admin/routes", json=same, headers=admin_a)).status_code == 422

    # L'autre compagnie ne voit ni ne modifie cette route.
    listed = (await client.get("/admin/routes", headers=admin_b)).json()
    assert listed["total"] == 0
    assert (await client.put(f"/admin/routes/{route['id']}", json={"prix_base": 1}, headers=admin_b)).status_code == 404

    upd = await client.put(f"/admin/routes/{route['id']}", json={"prix_base": 45}, headers=admin_a)
    assert upd.json()["prix_base"] == 45

    # Le super admin doit choisir la compagnie.
    sup = auth(world["users"]["super"])
    assert (await client.post("/admin/routes", json=_route(world), headers=sup)).status_code == 422
    assert (await client.post("/admin/routes", json=_route(world, compagnie_id=world["compagnie_b"]), headers=sup)).status_code == 201

    # Un client n'a pas accès.
    assert (await client.get("/admin/routes", headers=auth(world["users"]["client"]))).status_code == 403


@pytest.mark.asyncio
async def test_depart_serie_modification_et_suppression(client, world):
    admin_a = auth(world["users"]["admin_a"])
    route = (await client.post("/admin/routes", json=_route(world), headers=admin_a)).json()

    r = await client.post("/admin/voyages", json={
        "bateau_id": world["bateau_a"], "route_id": route["id"],
        "date_depart_programme": "2027-03-01T08:00:00+00:00",
        "occurrences": 3, "intervalle_jours": 7,
    }, headers=admin_a)
    assert r.status_code == 201, r.text
    voyages = r.json()
    assert len(voyages) == 3
    assert voyages[0]["prix_base"] == 40
    assert voyages[0]["places_disponibles_passagers"] == 100  # capacité du bateau
    assert voyages[2]["date_depart_programme"].startswith("2027-03-15")
    assert voyages[0]["date_arrivee_programmee"].startswith("2027-03-01T13:00")

    # Bateau d'une autre compagnie refusé, capacité dépassée refusée.
    bad = {"bateau_id": world["bateau_b"], "route_id": route["id"], "date_depart_programme": "2027-03-01T08:00:00+00:00"}
    assert (await client.post("/admin/voyages", json=bad, headers=admin_a)).status_code == 422
    over = {"bateau_id": world["bateau_a"], "route_id": route["id"], "date_depart_programme": "2027-03-01T08:00:00+00:00", "places_disponibles_passagers": 500}
    assert (await client.post("/admin/voyages", json=over, headers=admin_a)).status_code == 422

    vid = voyages[0]["id"]
    # Retard sans motif refusé, avec motif accepté.
    assert (await client.put(f"/admin/voyages/{vid}", json={"statut": "retarde"}, headers=admin_a)).status_code == 422
    ok = await client.put(f"/admin/voyages/{vid}", json={"statut": "retarde", "retard_motif": "Vent fort"}, headers=admin_a)
    assert ok.status_code == 200 and ok.json()["statut"] == "retarde"

    # Déplacer le départ garde la durée.
    moved = (await client.put(f"/admin/voyages/{vid}", json={"date_depart_programme": "2027-03-02T10:00:00+00:00"}, headers=admin_a)).json()
    assert moved["date_arrivee_programmee"].startswith("2027-03-02T15:00")

    # La liste renvoie places restantes et totales.
    listed = (await client.get("/admin/voyages", headers=admin_a)).json()
    item = next(v for v in listed["items"] if v["id"] == vid)
    assert item["places_totales_passagers"] == 100 and item["places_disponibles_passagers"] == 100

    # Autre compagnie : introuvable. Suppression d'un départ sans réservation : OK.
    assert (await client.delete(f"/admin/voyages/{vid}", headers=auth(world["users"]["admin_b"]))).status_code == 404
    assert (await client.delete(f"/admin/voyages/{vid}", headers=admin_a)).status_code == 204

    # Une route utilisée ne se supprime pas.
    assert (await client.delete(f"/admin/routes/{route['id']}", headers=admin_a)).status_code == 409
