"""Tableau de bord enrichi, aperçu public et recherche de traversées sur les données de démo."""
import pytest

from app.demo_seed import seed_demo
from app.models.utilisateur import RoleUtilisateur, Utilisateur
from app.dependencies import create_access_token
from sqlalchemy import select


@pytest.mark.asyncio
async def test_stats_apercu_traversees(client, session_maker):
    async with session_maker() as db:
        await seed_demo(db)
    async with session_maker() as db:
        admin = (await db.execute(select(Utilisateur).where(Utilisateur.email == "admin.tgx@demo.safari.app"))).scalar_one()
        token = create_access_token(data={"sub": admin.id})
    h = {"Authorization": f"Bearer {token}"}

    r = await client.get("/admin/stats", headers=h)
    assert r.status_code == 200, r.text
    s = r.json()
    assert len(s["serie_30_jours"]) == 30
    assert s["top_lignes"] and s["top_lignes"][0]["reservations"] > 0
    assert "mobile_money" in s["paiements_par_mode"]
    assert s["colis_total"] >= 0 and s["compagnies"] is None

    r = await client.get("/public/apercu")
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["compagnies"] == 4 and a["ports"] == 12 and a["lignes_populaires"]

    r = await client.get("/traversees", params={"page_size": 10})
    assert r.status_code == 200, r.text
    items = r.json()
    assert items and items[0]["port_depart"]["ville"] and items[0]["duree_minutes"] > 0
    dates = [i["date_depart_programme"] for i in items]
    assert dates == sorted(dates)


@pytest.mark.asyncio
async def test_detail_traversee(client, session_maker):
    async with session_maker() as db:
        await seed_demo(db)
    r = await client.get("/traversees", params={"page": 3, "page_size": 100})
    voyage = r.json()[0]
    d = await client.get(f"/traversees/{voyage['id']}")
    assert d.status_code == 200 and d.json()["id"] == voyage["id"]
    assert (await client.get("/traversees/999999")).status_code == 404
    assert (await client.get("/traversees/stream")).status_code == 200
