"""Lecture du journal d'activité.

Le super admin voit tout ; un admin compagnie voit les actions des comptes de
sa compagnie.
"""
from datetime import datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_admin_user
from app.models.journal import Journal, NiveauLog
from app.models.utilisateur import Utilisateur
from app.modules.admin.common import enum_value, page, read_scope

router = APIRouter(prefix="/admin/journal", tags=["Back-office : journal"])

AdminUser = Annotated[Utilisateur, Depends(get_admin_user)]
DB = Annotated[AsyncSession, Depends(get_db)]


class JournalOut(BaseModel):
    id: int
    date: datetime
    action: str
    details: Optional[str] = None
    niveau: NiveauLog
    ip_adresse: Optional[str] = None
    utilisateur_id: Optional[int] = None
    utilisateur_nom: Optional[str] = None
    utilisateur_email: Optional[str] = None
    utilisateur_role: Optional[str] = None


@router.get("")
async def list_journal(
    user: AdminUser,
    db: DB,
    compagnie_id: Optional[int] = None,
    niveau: Optional[NiveauLog] = None,
    q: Optional[str] = None,
    utilisateur_id: Optional[int] = None,
    date_min: Optional[datetime] = None,
    date_max: Optional[datetime] = None,
    page_no: int = Query(1, ge=1, alias="page"),
    page_size: int = Query(50, ge=1, le=200),
):
    scope = read_scope(user, compagnie_id)
    query = select(Journal, Utilisateur).outerjoin(Utilisateur, Utilisateur.id == Journal.utilisateur_id)
    if scope is not None:
        query = query.where(Utilisateur.compagnie_id == scope)
    if niveau:
        query = query.where(Journal.niveau_log == niveau)
    if utilisateur_id:
        query = query.where(Journal.utilisateur_id == utilisateur_id)
    if date_min:
        query = query.where(Journal.date_creation >= date_min)
    if date_max:
        query = query.where(Journal.date_creation <= date_max)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(
            Journal.action.ilike(like), Journal.details.ilike(like), Journal.ip_adresse.ilike(like),
            Utilisateur.email.ilike(like), Utilisateur.nom_complet.ilike(like),
        ))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(
        query.order_by(Journal.date_creation.desc(), Journal.id.desc()).offset((page_no - 1) * page_size).limit(page_size)
    )).all()
    items = [
        JournalOut(
            id=j.id, date=j.date_creation, action=j.action, details=j.details, niveau=j.niveau_log, ip_adresse=j.ip_adresse,
            utilisateur_id=j.utilisateur_id,
            utilisateur_nom=(u.nom_complet or u.username) if u else None,
            utilisateur_email=u.email if u else None,
            utilisateur_role=enum_value(u.role) if u else None,
        )
        for j, u in rows
    ]
    return page(items, total or 0, page_no, page_size)
