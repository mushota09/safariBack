"""Notifications du compte connecté."""
from datetime import datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.models.notification import Notification, TypeNotification
from app.models.utilisateur import Utilisateur
from app.modules.admin.common import page

router = APIRouter(prefix="/notifications", tags=["Notifications"])

CurrentUser = Annotated[Utilisateur, Depends(get_current_user)]
DB = Annotated[AsyncSession, Depends(get_db)]


class NotificationOut(BaseModel):
    id: int
    type: TypeNotification
    titre: str
    message: str
    lien: Optional[str] = None
    lu: bool
    date_creation: datetime


class NonLues(BaseModel):
    non_lues: int


async def _owned(db: AsyncSession, user: Utilisateur, notification_id: int) -> Notification:
    notif = await db.get(Notification, notification_id)
    if not notif or notif.utilisateur_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification introuvable")
    return notif


@router.get("")
async def list_notifications(
    user: CurrentUser,
    db: DB,
    non_lues: bool = False,
    type: Optional[TypeNotification] = None,
    page_no: int = Query(1, ge=1, alias="page"),
    page_size: int = Query(20, ge=1, le=100),
):
    query = select(Notification).where(Notification.utilisateur_id == user.id)
    if non_lues:
        query = query.where(Notification.lu.is_(False))
    if type:
        query = query.where(Notification.type == type)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(
        query.order_by(Notification.date_creation.desc(), Notification.id.desc()).offset((page_no - 1) * page_size).limit(page_size)
    )).scalars().all()
    data = page([NotificationOut.model_validate(n, from_attributes=True) for n in rows], total or 0, page_no, page_size)
    data["non_lues"] = await db.scalar(
        select(func.count(Notification.id)).where(Notification.utilisateur_id == user.id, Notification.lu.is_(False))
    ) or 0
    return data


@router.get("/non-lues", response_model=NonLues)
async def count_unread(user: CurrentUser, db: DB):
    n = await db.scalar(select(func.count(Notification.id)).where(Notification.utilisateur_id == user.id, Notification.lu.is_(False)))
    return NonLues(non_lues=n or 0)


@router.post("/{notification_id}/lue", response_model=NotificationOut)
async def mark_read(notification_id: int, user: CurrentUser, db: DB, lu: bool = True):
    notif = await _owned(db, user, notification_id)
    notif.lu = lu
    await db.commit()
    await db.refresh(notif)
    return NotificationOut.model_validate(notif, from_attributes=True)


@router.post("/tout-lire", response_model=NonLues)
async def mark_all_read(user: CurrentUser, db: DB):
    await db.execute(update(Notification).where(Notification.utilisateur_id == user.id, Notification.lu.is_(False)).values(lu=True))
    await db.commit()
    return NonLues(non_lues=0)


@router.delete("/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_notification(notification_id: int, user: CurrentUser, db: DB):
    notif = await _owned(db, user, notification_id)
    await db.delete(notif)
    await db.commit()


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_read(user: CurrentUser, db: DB):
    """Supprime les notifications déjà lues."""
    await db.execute(delete(Notification).where(Notification.utilisateur_id == user.id, Notification.lu.is_(True)))
    await db.commit()
