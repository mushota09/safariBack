"""Agents d'embarquement : comptes qui scannent les billets avant le départ."""
from datetime import datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_admin_user
from app.models.compagnie import CompagnieBateau
from app.models.utilisateur import RoleUtilisateur, Utilisateur
from app.modules.admin.common import ensure_owned, page, read_scope, write_company
from app.modules.auth.service import auth_service

router = APIRouter(prefix="/admin/agents", tags=["Back-office : agents"])

AdminUser = Annotated[Utilisateur, Depends(get_admin_user)]
DB = Annotated[AsyncSession, Depends(get_db)]


class AgentCreate(BaseModel):
    email: EmailStr
    nom_complet: str = Field(min_length=2, max_length=200)
    numero_telephone: Optional[str] = Field(default=None, max_length=20)
    password: str = Field(min_length=8, max_length=128)
    compagnie_id: Optional[int] = None

    @field_validator("numero_telephone")
    @classmethod
    def _blank(cls, v):
        return v.strip() or None if isinstance(v, str) else v


class AgentUpdate(BaseModel):
    nom_complet: Optional[str] = Field(default=None, min_length=2, max_length=200)
    numero_telephone: Optional[str] = Field(default=None, max_length=20)
    is_active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)


class AgentOut(BaseModel):
    id: int
    email: str
    nom_complet: Optional[str]
    numero_telephone: Optional[str]
    is_active: bool
    compagnie_id: Optional[int]
    compagnie_nom: Optional[str] = None
    date_creation: datetime


def _out(u: Utilisateur, compagnie_nom: Optional[str] = None) -> AgentOut:
    return AgentOut(
        id=u.id,
        email=u.email,
        nom_complet=u.nom_complet,
        numero_telephone=u.numero_telephone,
        is_active=u.is_active,
        compagnie_id=u.compagnie_id,
        compagnie_nom=compagnie_nom,
        date_creation=u.date_creation,
    )


async def _get_agent(db: AsyncSession, agent_id: int, user: Utilisateur) -> Utilisateur:
    agent = await db.get(Utilisateur, agent_id)
    if not agent or agent.role != RoleUtilisateur.agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent introuvable")
    ensure_owned(user, agent.compagnie_id)
    return agent


@router.get("")
async def list_agents(
    user: AdminUser,
    db: DB,
    compagnie_id: Optional[int] = None,
    q: Optional[str] = None,
    page_no: int = Query(1, ge=1, alias="page"),
    page_size: int = Query(50, ge=1, le=200),
):
    scope = read_scope(user, compagnie_id)
    query = (
        select(Utilisateur, CompagnieBateau.nom)
        .outerjoin(CompagnieBateau, CompagnieBateau.id == Utilisateur.compagnie_id)
        .where(Utilisateur.role == RoleUtilisateur.agent)
    )
    if scope is not None:
        query = query.where(Utilisateur.compagnie_id == scope)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(Utilisateur.nom_complet.ilike(like), Utilisateur.email.ilike(like), Utilisateur.numero_telephone.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(query.order_by(Utilisateur.nom_complet).offset((page_no - 1) * page_size).limit(page_size))).all()
    return page([_out(u, nom) for u, nom in rows], total or 0, page_no, page_size)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=AgentOut)
async def create_agent(payload: AgentCreate, user: AdminUser, db: DB):
    compagnie_id = write_company(user, payload.compagnie_id)
    if not await db.get(CompagnieBateau, compagnie_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compagnie introuvable")
    email = payload.email.lower()
    if await db.scalar(select(Utilisateur.id).where(Utilisateur.email == email)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Un compte existe déjà avec cet e-mail")
    if payload.numero_telephone and await db.scalar(
        select(Utilisateur.id).where(Utilisateur.numero_telephone == payload.numero_telephone)
    ):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce numéro est déjà utilisé")
    base = email.split("@")[0][:40]
    username, n = base, 1
    while await db.scalar(select(Utilisateur.id).where(Utilisateur.username == username)):
        n += 1
        username = f"{base}{n}"
    agent = Utilisateur(
        username=username,
        email=email,
        numero_telephone=payload.numero_telephone,
        hashed_password=auth_service.get_password_hash(payload.password),
        nom_complet=payload.nom_complet.strip(),
        role=RoleUtilisateur.agent,
        compagnie_id=compagnie_id,
        is_active=True,
    )
    db.add(agent)
    await db.commit()
    await db.refresh(agent)
    return _out(agent)


@router.put("/{agent_id}", response_model=AgentOut)
async def update_agent(agent_id: int, payload: AgentUpdate, user: AdminUser, db: DB):
    agent = await _get_agent(db, agent_id, user)
    data = payload.model_dump(exclude_unset=True)
    if "numero_telephone" in data:
        phone = (data["numero_telephone"] or "").strip() or None
        if phone and await db.scalar(
            select(Utilisateur.id).where(Utilisateur.numero_telephone == phone, Utilisateur.id != agent.id)
        ):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce numéro est déjà utilisé")
        agent.numero_telephone = phone
    if data.get("nom_complet"):
        agent.nom_complet = data["nom_complet"].strip()
    if "is_active" in data and data["is_active"] is not None:
        agent.is_active = data["is_active"]
    if data.get("password"):
        agent.hashed_password = auth_service.get_password_hash(data["password"])
    await db.commit()
    await db.refresh(agent)
    return _out(agent)


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_agent(agent_id: int, user: AdminUser, db: DB):
    """Désactive le compte (l'historique des scans reste lié à lui)."""
    agent = await _get_agent(db, agent_id, user)
    agent.is_active = False
    await db.commit()
