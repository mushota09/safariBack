"""Équipage des bateaux, par compagnie."""
from datetime import date, datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_admin_user
from app.models.compagnie import Bateau, CompagnieBateau
from app.models.equipage import MembreEquipage, PosteEquipage, StatutEquipage
from app.models.utilisateur import Utilisateur
from app.modules.admin.common import ensure_owned, page, read_scope, write_company

router = APIRouter(prefix="/admin/equipage", tags=["Back-office : équipage"])

AdminUser = Annotated[Utilisateur, Depends(get_admin_user)]
DB = Annotated[AsyncSession, Depends(get_db)]


class MembreBase(BaseModel):
    nom_complet: str = Field(min_length=2, max_length=200)
    poste: PosteEquipage = PosteEquipage.matelot
    bateau_id: Optional[int] = None
    telephone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[str] = Field(default=None, max_length=255)
    numero_licence: Optional[str] = Field(default=None, max_length=80)
    date_expiration_licence: Optional[date] = None
    statut: StatutEquipage = StatutEquipage.actif
    photo_url: Optional[str] = Field(default=None, max_length=500, pattern=r"^https?://")
    notes: Optional[str] = Field(default=None, max_length=2000)


class MembreCreate(MembreBase):
    compagnie_id: Optional[int] = None


class MembreUpdate(BaseModel):
    nom_complet: Optional[str] = Field(default=None, min_length=2, max_length=200)
    poste: Optional[PosteEquipage] = None
    bateau_id: Optional[int] = None
    telephone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[str] = Field(default=None, max_length=255)
    numero_licence: Optional[str] = Field(default=None, max_length=80)
    date_expiration_licence: Optional[date] = None
    statut: Optional[StatutEquipage] = None
    photo_url: Optional[str] = Field(default=None, max_length=500, pattern=r"^https?://")
    notes: Optional[str] = Field(default=None, max_length=2000)


class MembreOut(MembreBase):
    id: int
    compagnie_id: int
    compagnie_nom: Optional[str] = None
    bateau_nom: Optional[str] = None
    date_creation: datetime


async def _check_bateau(db: AsyncSession, bateau_id: Optional[int], compagnie_id: int) -> Optional[str]:
    if bateau_id is None:
        return None
    bateau = await db.get(Bateau, bateau_id)
    if not bateau or bateau.compagnie_id != compagnie_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Ce bateau n'appartient pas à la compagnie")
    return bateau.nom


def _out(m: MembreEquipage, compagnie_nom: Optional[str], bateau_nom: Optional[str]) -> MembreOut:
    return MembreOut(
        id=m.id,
        compagnie_id=m.compagnie_id,
        compagnie_nom=compagnie_nom,
        bateau_nom=bateau_nom,
        date_creation=m.date_creation,
        nom_complet=m.nom_complet,
        poste=m.poste,
        bateau_id=m.bateau_id,
        telephone=m.telephone,
        email=m.email,
        numero_licence=m.numero_licence,
        date_expiration_licence=m.date_expiration_licence,
        statut=m.statut,
        photo_url=m.photo_url,
        notes=m.notes,
    )


@router.get("")
async def list_membres(
    user: AdminUser,
    db: DB,
    compagnie_id: Optional[int] = None,
    bateau_id: Optional[int] = None,
    poste: Optional[PosteEquipage] = None,
    statut: Optional[StatutEquipage] = None,
    q: Optional[str] = None,
    page_no: int = Query(1, ge=1, alias="page"),
    page_size: int = Query(50, ge=1, le=200),
):
    scope = read_scope(user, compagnie_id)
    query = (
        select(MembreEquipage, CompagnieBateau.nom, Bateau.nom)
        .join(CompagnieBateau, CompagnieBateau.id == MembreEquipage.compagnie_id)
        .outerjoin(Bateau, Bateau.id == MembreEquipage.bateau_id)
    )
    if scope is not None:
        query = query.where(MembreEquipage.compagnie_id == scope)
    if bateau_id:
        query = query.where(MembreEquipage.bateau_id == bateau_id)
    if poste:
        query = query.where(MembreEquipage.poste == poste)
    if statut:
        query = query.where(MembreEquipage.statut == statut)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(MembreEquipage.nom_complet.ilike(like), MembreEquipage.numero_licence.ilike(like), MembreEquipage.telephone.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(query.order_by(MembreEquipage.nom_complet).offset((page_no - 1) * page_size).limit(page_size))).all()
    return page([_out(m, c, b) for m, c, b in rows], total or 0, page_no, page_size)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=MembreOut)
async def create_membre(payload: MembreCreate, user: AdminUser, db: DB):
    compagnie_id = write_company(user, payload.compagnie_id)
    compagnie = await db.get(CompagnieBateau, compagnie_id)
    if not compagnie:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compagnie introuvable")
    bateau_nom = await _check_bateau(db, payload.bateau_id, compagnie_id)
    membre = MembreEquipage(compagnie_id=compagnie_id, **payload.model_dump(exclude={"compagnie_id"}))
    db.add(membre)
    await db.commit()
    await db.refresh(membre)
    return _out(membre, compagnie.nom, bateau_nom)


@router.put("/{membre_id}", response_model=MembreOut)
async def update_membre(membre_id: int, payload: MembreUpdate, user: AdminUser, db: DB):
    membre = await db.get(MembreEquipage, membre_id)
    if not membre:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Membre introuvable")
    ensure_owned(user, membre.compagnie_id)
    data = payload.model_dump(exclude_unset=True)
    if "bateau_id" in data:
        await _check_bateau(db, data["bateau_id"], membre.compagnie_id)
    for key, value in data.items():
        setattr(membre, key, value)
    await db.commit()
    await db.refresh(membre)
    compagnie = await db.get(CompagnieBateau, membre.compagnie_id)
    bateau = await db.get(Bateau, membre.bateau_id) if membre.bateau_id else None
    return _out(membre, compagnie.nom if compagnie else None, bateau.nom if bateau else None)


@router.delete("/{membre_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_membre(membre_id: int, user: AdminUser, db: DB):
    membre = await db.get(MembreEquipage, membre_id)
    if not membre:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Membre introuvable")
    ensure_owned(user, membre.compagnie_id)
    await db.delete(membre)
    await db.commit()
