"""Tarifs saisonniers, codes promo et prix appliqué à la réservation."""
from datetime import date, timedelta

import pytest

from tests.conftest import auth

pytestmark = pytest.mark.asyncio


async def _route_et_depart(client, world, headers, jour: date):
    route = (await client.post("/admin/routes", json={
        "port_depart_id": world["port_1"], "port_arrivee_id": world["port_2"], "prix_base": 40, "duree_estimative": 300,
    }, headers=headers)).json()
    voyages = (await client.post("/admin/voyages", json={
        "bateau_id": world["bateau_a"], "route_id": route["id"], "date_depart_programme": f"{jour.isoformat()}T08:00:00+00:00",
    }, headers=headers)).json()
    return route, voyages[0]


async def test_saison_appliquee_au_prix_et_chevauchement_refuse(client, world):
    admin_a = auth(world["users"]["admin_a"])
    jour = date.today() + timedelta(days=20)
    route, voyage = await _route_et_depart(client, world, admin_a, jour)

    r = await client.post("/admin/tarifs", json={
        "route_id": route["id"], "type_saison": "haute",
        "date_debut": (jour - timedelta(days=5)).isoformat(), "date_fin": (jour + timedelta(days=5)).isoformat(),
        "coefficient": 1.5,
    }, headers=admin_a)
    assert r.status_code == 201, r.text
    assert r.json()["prix_saison"] == 60

    # Chevauchement refusé ; dates à l'envers refusées.
    overlap = {"route_id": route["id"], "type_saison": "basse", "date_debut": jour.isoformat(), "date_fin": (jour + timedelta(days=30)).isoformat(), "coefficient": 0.8}
    assert (await client.post("/admin/tarifs", json=overlap, headers=admin_a)).status_code == 409
    reverse = {**overlap, "date_debut": (jour + timedelta(days=60)).isoformat(), "date_fin": (jour + timedelta(days=50)).isoformat()}
    assert (await client.post("/admin/tarifs", json=reverse, headers=admin_a)).status_code == 422

    # Une autre compagnie ne peut pas toucher à cette route.
    other = {**overlap, "date_debut": (jour + timedelta(days=90)).isoformat(), "date_fin": (jour + timedelta(days=95)).isoformat()}
    assert (await client.post("/admin/tarifs", json=other, headers=auth(world["users"]["admin_b"]))).status_code == 404

    # Le prix public tient compte de la saison.
    listed = (await client.get("/traversees")).json()
    item = next(t for t in listed if t["id"] == voyage["id"])
    assert item["prix_unitaire"] == 60


async def test_code_promo_verifie_puis_applique_et_compte(client, world):
    admin_a = auth(world["users"]["admin_a"])
    jour = date.today() + timedelta(days=10)
    _, voyage = await _route_et_depart(client, world, admin_a, jour)

    promo = {
        "code_promo": "noel10", "type_reduction": "pourcentage", "valeur_reduction": 10,
        "date_debut": date.today().isoformat(), "date_fin": (date.today() + timedelta(days=30)).isoformat(),
        "nombre_utilisations_max": 1,
    }
    r = await client.post("/admin/promotions", json=promo, headers=admin_a)
    assert r.status_code == 201, r.text
    assert r.json()["code_promo"] == "NOEL10"
    assert (await client.post("/admin/promotions", json=promo, headers=admin_a)).status_code == 409
    assert (await client.post("/admin/promotions", json={**promo, "code_promo": "TROP", "valeur_reduction": 150}, headers=admin_a)).status_code == 422

    ok = await client.get("/promotions/verifier", params={"code": "noel10", "voyage_id": voyage["id"], "montant": 80})
    assert ok.status_code == 200, ok.text
    assert ok.json()["remise"] == 8 and ok.json()["montant_apres_remise"] == 72
    assert (await client.get("/promotions/verifier", params={"code": "INCONNU", "voyage_id": voyage["id"]})).status_code == 422

    client_h = auth(world["users"]["client"])
    resa = await client.post("/reservations", json={
        "voyage_id": voyage["id"], "type_reservation": "passager", "nombre_passagers": 2, "code_promo": "NOEL10",
    }, headers=client_h)
    assert resa.status_code == 200, resa.text
    assert resa.json()["montant_total"] == 72

    # Utilisation unique : le code est épuisé.
    again = await client.post("/reservations", json={
        "voyage_id": voyage["id"], "type_reservation": "passager", "nombre_passagers": 1, "code_promo": "NOEL10",
    }, headers=client_h)
    assert again.status_code == 422
    listed = (await client.get("/admin/promotions", headers=admin_a)).json()
    assert listed["items"][0]["nombre_utilisations"] == 1

    # Le code d'une compagnie ne vaut pas pour une autre.
    assert (await client.get("/admin/promotions", headers=auth(world["users"]["admin_b"]))).json()["total"] == 0
