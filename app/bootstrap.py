"""Création du premier compte super administrateur au démarrage.

Rien n'est fait si BOOTSTRAP_ADMIN_EMAIL ou BOOTSTRAP_ADMIN_PASSWORD est vide,
ou si un super administrateur existe déjà.
"""
from sqlalchemy import or_, select

from app.config import settings
from app.database import async_session_maker
from app.models.utilisateur import RoleUtilisateur, Utilisateur
from app.modules.auth.service import auth_service


async def bootstrap_super_admin() -> None:
    email = settings.BOOTSTRAP_ADMIN_EMAIL.strip().lower()
    password = settings.BOOTSTRAP_ADMIN_PASSWORD
    if not email or not password:
        return
    if len(password) < 12:
        print("⚠️ BOOTSTRAP_ADMIN_PASSWORD trop court (12 caractères minimum), compte non créé.")
        return
    try:
        async with async_session_maker() as db:
            existing = await db.scalar(
                select(Utilisateur.id).where(
                    or_(Utilisateur.role == RoleUtilisateur.super_admin, Utilisateur.is_superuser.is_(True))
                ).limit(1)
            )
            if existing:
                return
            if await db.scalar(select(Utilisateur.id).where(Utilisateur.email == email)):
                print("⚠️ Un compte existe déjà avec BOOTSTRAP_ADMIN_EMAIL, il n'est pas promu automatiquement.")
                return
            db.add(
                Utilisateur(
                    username=email.split("@")[0][:50],
                    email=email,
                    hashed_password=auth_service.get_password_hash(password),
                    is_active=True,
                    is_superuser=True,
                    role=RoleUtilisateur.super_admin,
                    nom_complet="Super administrateur",
                )
            )
            await db.commit()
            print("✅ Compte super administrateur initial créé.")
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ Création du super administrateur impossible : {exc}")
