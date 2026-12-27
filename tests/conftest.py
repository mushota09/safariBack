"""Tests de l'API sur une base SQLite en mémoire (aucun service externe)."""
import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test")
os.environ.setdefault("SECRET_KEY", "cle-de-test-uniquement")
os.environ["REDIS_URL"] = ""

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.database import get_db  # noqa: E402
from app.dependencies import create_access_token  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, Bateau, CompagnieBateau, Pays, Port, Ville  # noqa: E402
from app.models.utilisateur import RoleUtilisateur, Utilisateur  # noqa: E402
from app.modules.auth.service import auth_service  # noqa: E402


@pytest_asyncio.fixture
async def session_maker():
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _get_db():
        async with maker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = _get_db
    yield maker
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest_asyncio.fixture
async def client(session_maker):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def world(session_maker):
    """Deux compagnies, un admin et un agent par compagnie, un super admin, un client, deux ports."""
    async with session_maker() as db:
        a = CompagnieBateau(nom="Lac Express", numero_licence="LIC-A", code_admin="LACX")
        b = CompagnieBateau(nom="Tanganyika Lines", numero_licence="LIC-B", code_admin="TGL")
        db.add_all([a, b])
        await db.flush()
        pays = Pays(nom="RDC", code="CD")
        db.add(pays)
        await db.flush()
        ville = Ville(pays_id=pays.id, nom="Kalemie")
        db.add(ville)
        await db.flush()
        p1 = Port(ville_id=ville.id, nom="Port de Kalemie", code_international="CDKLM", latitude=-5.94, longitude=29.19)
        p2 = Port(ville_id=ville.id, nom="Port d'Uvira", code_international="CDUVI", latitude=-3.39, longitude=29.14)
        db.add_all([p1, p2])
        await db.flush()
        bateau_a = Bateau(compagnie_id=a.id, nom="Mwami", immatriculation="IMM-A", capacite_passagers=100)
        bateau_b = Bateau(compagnie_id=b.id, nom="Bwana", immatriculation="IMM-B", capacite_passagers=80)
        db.add_all([bateau_a, bateau_b])

        def user(email, role, compagnie_id=None, superuser=False):
            return Utilisateur(
                username=email.split("@")[0],
                email=email,
                hashed_password=auth_service.get_password_hash("motdepasse-solide"),
                role=role,
                compagnie_id=compagnie_id,
                is_superuser=superuser,
                is_active=True,
                nom_complet=email.split("@")[0].title(),
            )

        users = {
            "super": user("super@safari-test.com", RoleUtilisateur.super_admin, superuser=True),
            "admin_a": user("admin.a@safari-test.com", RoleUtilisateur.admin_compagnie, a.id),
            "admin_b": user("admin.b@safari-test.com", RoleUtilisateur.admin_compagnie, b.id),
            "client": user("client@safari-test.com", RoleUtilisateur.client),
        }
        db.add_all(users.values())
        await db.commit()
        ids = {k: u.id for k, u in users.items()}
        return {
            "compagnie_a": a.id,
            "compagnie_b": b.id,
            "bateau_a": bateau_a.id,
            "bateau_b": bateau_b.id,
            "port_1": p1.id,
            "port_2": p2.id,
            "users": ids,
        }


def auth(user_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token({'sub': user_id})}"}
