import pytest

from tests.conftest import auth

pytestmark = pytest.mark.asyncio


async def creer_agent(client, admin_id, email="agent.a@safari-test.com", **extra):
    payload = {"email": email, "nom_complet": "Agent A", "password": "agent-solide", **extra}
    return await client.post("/admin/agents", json=payload, headers=auth(admin_id))


async def test_admin_cree_un_agent_de_sa_compagnie(client, world):
    r = await creer_agent(client, world["users"]["admin_a"], compagnie_id=world["compagnie_b"])
    assert r.status_code == 201, r.text
    # un admin compagnie ne choisit pas la compagnie : c'est toujours la sienne
    assert r.json()["compagnie_id"] == world["compagnie_a"]


async def test_agent_se_connecte_et_voit_son_espace(client, world):
    await creer_agent(client, world["users"]["admin_a"])
    login = await client.post("/auth/login", json={"username": "agent.a@safari-test.com", "password": "agent-solide"})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    me = await client.get("/auth/me", headers=headers)
    assert me.json()["role"] == "agent"
    # lecture opérationnelle autorisée, gestion refusée
    assert (await client.get("/admin/voyages", headers=headers)).status_code == 200
    assert (await client.get("/admin/reservations", headers=headers)).status_code == 200
    assert (await client.get("/admin/agents", headers=headers)).status_code == 403
    assert (await client.get("/admin/colis", headers=headers)).status_code == 403


async def test_admin_ne_voit_pas_les_agents_d_une_autre_compagnie(client, world):
    r = await creer_agent(client, world["users"]["admin_a"])
    agent_id = r.json()["id"]
    liste_b = await client.get("/admin/agents", headers=auth(world["users"]["admin_b"]))
    assert liste_b.json()["total"] == 0
    modif = await client.put(f"/admin/agents/{agent_id}", json={"is_active": False}, headers=auth(world["users"]["admin_b"]))
    assert modif.status_code == 404


async def test_super_admin_doit_choisir_la_compagnie(client, world):
    r = await creer_agent(client, world["users"]["super"])
    assert r.status_code == 422
    r = await creer_agent(client, world["users"]["super"], compagnie_id=world["compagnie_b"])
    assert r.status_code == 201
    assert r.json()["compagnie_id"] == world["compagnie_b"]


async def test_agent_desactive_ne_peut_plus_se_connecter(client, world):
    r = await creer_agent(client, world["users"]["admin_a"])
    await client.delete(f"/admin/agents/{r.json()['id']}", headers=auth(world["users"]["admin_a"]))
    login = await client.post("/auth/login", json={"username": "agent.a@safari-test.com", "password": "agent-solide"})
    assert login.status_code in (401, 403)


async def test_email_deja_utilise(client, world):
    await creer_agent(client, world["users"]["admin_a"])
    r = await creer_agent(client, world["users"]["admin_a"])
    assert r.status_code == 409
