"""Mot de passe oublié : lien signé, valable 30 minutes et une seule fois.

Le jeton contient une empreinte du mot de passe actuel : dès que le mot de
passe change, les anciens liens ne marchent plus. Sans SMTP configuré, le lien
n'est pas envoyé par e-mail : il apparaît dans les journaux du serveur, et un
admin peut en générer un depuis le back-office.
"""
import hashlib
import time
from datetime import datetime, timedelta, timezone
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from jose import JWTError, jwt
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.dependencies import get_admin_user
from app.models.notification import TypeNotification
from app.models.utilisateur import Utilisateur
from app.modules.admin.common import is_super
from app.modules.auth.service import auth_service
from app.services.notifications import envoyer_email, notifier

router = APIRouter(prefix="/auth", tags=["Authentication"])
admin_router = APIRouter(prefix="/admin/utilisateurs", tags=["Back-office : comptes"])

DB = Annotated[AsyncSession, Depends(get_db)]
VALIDITE_MINUTES = 30
_DERNIERES_DEMANDES: dict[str, float] = {}


class ForgotPassword(BaseModel):
    email: EmailStr


class ResetPassword(BaseModel):
    token: str = Field(min_length=20)
    new_password: str = Field(min_length=8, max_length=128)


class LienReinitialisation(BaseModel):
    lien: str
    expire_a: datetime
    email: str


def _empreinte(user: Utilisateur) -> str:
    return hashlib.sha256(f"{user.id}:{user.hashed_password}".encode()).hexdigest()[:24]


def creer_lien(user: Utilisateur) -> tuple[str, datetime]:
    expire = datetime.now(timezone.utc) + timedelta(minutes=VALIDITE_MINUTES)
    token = jwt.encode(
        {"sub": str(user.id), "type": "reset", "fp": _empreinte(user), "exp": expire},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    return f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={token}", expire


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(payload: ForgotPassword, db: DB):
    """Toujours la même réponse, que le compte existe ou non."""
    message = {"message": "Si un compte existe pour cette adresse, un lien de réinitialisation vient d'être envoyé."}
    email = payload.email.strip().lower()
    now = time.monotonic()
    if now - _DERNIERES_DEMANDES.get(email, -1e9) < 60:
        return message
    _DERNIERES_DEMANDES[email] = now

    user = (await db.execute(select(Utilisateur).where(func.lower(Utilisateur.email) == email))).scalar_one_or_none()
    if not user or not user.is_active:
        return message
    lien, _ = creer_lien(user)
    if settings.smtp_enabled:
        envoyer_email(
            user.email,
            "Réinitialisez votre mot de passe",
            f"Vous avez demandé à changer votre mot de passe Safari. Ce lien est valable {VALIDITE_MINUTES} minutes. "
            "Si vous n'êtes pas à l'origine de cette demande, ignorez ce message.",
            lien,
        )
    else:
        # Pas de SMTP : le lien reste visible uniquement dans les journaux du serveur.
        print(f"[mot de passe oublié] compte {user.id} : {lien}")
    return message


@router.post("/reset-password")
async def reset_password(payload: ResetPassword, db: DB):
    invalid = HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Ce lien n'est plus valable. Demandez-en un nouveau.")
    try:
        data = jwt.decode(payload.token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if data.get("type") != "reset":
            raise invalid
        user_id = int(data.get("sub"))
    except (JWTError, TypeError, ValueError):
        raise invalid
    user = await db.get(Utilisateur, user_id)
    if not user or not user.is_active or data.get("fp") != _empreinte(user):
        raise invalid
    user.hashed_password = auth_service.get_password_hash(payload.new_password)
    notifier(db, user, "Mot de passe modifié", "Le mot de passe de votre compte vient d'être réinitialisé. Si ce n'est pas vous, contactez votre compagnie.", TypeNotification.compte)
    await db.commit()
    return {"message": "Mot de passe modifié. Vous pouvez vous connecter."}


@admin_router.post("/{utilisateur_id}/reset-link", response_model=LienReinitialisation)
async def generer_lien(utilisateur_id: int, admin: Annotated[Utilisateur, Depends(get_admin_user)], db: DB):
    """Lien à transmettre à la personne (par message) quand l'e-mail n'est pas configuré."""
    user = await db.get(Utilisateur, utilisateur_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    if not is_super(admin):
        if user.compagnie_id != admin.compagnie_id or user.id == admin.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
        if is_super(user):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Action réservée au super admin")
    lien, expire = creer_lien(user)
    return LienReinitialisation(lien=lien, expire_a=expire, email=user.email)
