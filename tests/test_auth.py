import pytest

from tests.conftest import auth

pytestmark = pytest.mark.asyncio


async def test_connexion_par_email_et_profil(client, world):
    r = await client.post("/auth/login", json={"username": "client@safari-test.com", "password": "motdepasse-solide"})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["role"] == "client"


async def test_mauvais_mot_de_passe_refuse(client, world):
    r = await client.post("/auth/login", json={"username": "client@safari-test.com", "password": "faux"})
    assert r.status_code == 401


async def test_connexion_admin_exige_le_bon_code_compagnie(client, world):
    ok = await client.post("/auth/admin/login", json={"email": "admin.a@safari-test.com", "password": "motdepasse-solide", "company_code": "LACX"})
    assert ok.status_code == 200
    ko = await client.post("/auth/admin/login", json={"email": "admin.a@safari-test.com", "password": "motdepasse-solide", "company_code": "TGL"})
    assert ko.status_code == 401


async def test_jeton_de_rafraichissement_refuse_comme_acces(client, world):
    r = await client.post("/auth/login", json={"username": "client@safari-test.com", "password": "motdepasse-solide"})
    refresh = r.json()["refresh_token"]
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {refresh}"})
    assert me.status_code == 401


async def test_client_refuse_au_back_office(client, world):
    r = await client.get("/admin/reservations", headers=auth(world["users"]["client"]))
    assert r.status_code == 403


async def test_google_non_configure_repond_503(client, world):
    r = await client.get("/auth/google/login")
    assert r.status_code == 503
