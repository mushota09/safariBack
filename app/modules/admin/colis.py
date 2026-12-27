"""Envoi de colis : enregistrement au guichet, suivi par le destinataire."""
import secrets
import string
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.database import get_db
from app.dependencies import get_admin_user
from app.models.colis import Colis, StatutColis
from app.models.compagnie import Bateau, CompagnieBateau
from app.models.geographie import Port
from app.models.utilisateur import Utilisateur
from app.models.voyage import ProgrammeVoyage
from app.modules.admin.common import ensure_owned, page, read_scope, write_company

router = APIRouter(prefix="/admin/colis", tags=["Back-office : colis"])
public_router = APIRouter(prefix="/colis", tags=["Colis"])

AdminUser = Annotated[Utilisateur, Depends(get_admin_user)]
DB = Annotated[AsyncSession, Depends(get_db)]

PortDepart = aliased(Port)
PortArrivee = aliased(Port)


class ColisBase(BaseModel):
    voyage_id: Optional[int] = None
    port_depart_id: Optional[int] = None
    port_arrivee_id: Optional[int] = None
    expediteur_nom: str = Field(min_length=2, max_length=200)
    expediteur_telephone: str = Field(min_length=6, max_length=30)
    destinataire_nom: str = Field(min_length=2, max_length=200)
    destinataire_telephone: str = Field(min_length=6, max_length=30)
    description: str = Field(min_length=2, max_length=500)
    poids_kg: Optional[Decimal] = Field(default=None, ge=0)
    valeur_declaree: Optional[Decimal] = Field(default=None, ge=0)
    prix: Decimal = Field(default=Decimal("0"), ge=0)
    notes: Optional[str] = Field(default=None, max_length=2000)


class ColisCreate(ColisBase):
    compagnie_id: Optional[int] = None


class ColisUpdate(BaseModel):
    voyage_id: Optional[int] = None
    port_depart_id: Optional[int] = None
    port_arrivee_id: Optional[int] = None
    expediteur_nom: Optional[str] = Field(default=None, min_length=2, max_length=200)
    expediteur_telephone: Optional[str] = Field(default=None, min_length=6, max_length=30)
    destinataire_nom: Optional[str] = Field(default=None, min_length=2, max_length=200)
    destinataire_telephone: Optional[str] = Field(default=None, min_length=6, max_length=30)
    description: Optional[str] = Field(default=None, min_length=2, max_length=500)
    poids_kg: Optional[Decimal] = Field(default=None, ge=0)
    valeur_declaree: Optional[Decimal] = Field(default=None, ge=0)
    prix: Optional[Decimal] = Field(default=None, ge=0)
    statut: Optional[StatutColis] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


class ColisOut(ColisBase):
    id: int
    code_suivi: str
    compagnie_id: int
    compagnie_nom: Optional[str] = None
    port_depart_nom: Optional[str] = None
    port_arrivee_nom: Optional[str] = None
    voyage_date: Optional[datetime] = None
    statut: StatutColis
    date_creation: datetime
    date_livraison: Optional[datetime] = None


class SuiviColis(BaseModel):
    code_suivi: str
    statut: StatutColis
    compagnie_nom: Optional[str]
    port_depart_nom: Optional[str]
    port_arrivee_nom: Optional[str]
    voyage_date: Optional[datetime]
    date_creation: datetime
    date_livraison: Optional[datetime]


def _base_query():
    return (
        select(Colis, CompagnieBateau.nom, PortDepart.nom, PortArrivee.nom, ProgrammeVoyage.date_depart_programme)
        .join(CompagnieBateau, CompagnieBateau.id == Colis.compagnie_id)
        .outerjoin(PortDepart, PortDepart.id == Colis.port_depart_id)
        .outerjoin(PortArrivee, PortArrivee.id == Colis.port_arrivee_id)
        .outerjoin(ProgrammeVoyage, ProgrammeVoyage.id == Colis.voyage_id)
    )


def _out(row) -> ColisOut:
    c, compagnie, dep, arr, vdate = row
    return ColisOut(
        id=c.id,
        code_suivi=c.code_suivi,
        compagnie_id=c.compagnie_id,
        compagnie_nom=compagnie,
        port_depart_nom=dep,
        port_arrivee_nom=arr,
        voyage_date=vdate,
        statut=c.statut,
        date_creation=c.date_creation,
        date_livraison=c.date_livraison,
        voyage_id=c.voyage_id,
        port_depart_id=c.port_depart_id,
        port_arrivee_id=c.port_arrivee_id,
        expediteur_nom=c.expediteur_nom,
        expediteur_telephone=c.expediteur_telephone,
        destinataire_nom=c.destinataire_nom,
        destinataire_telephone=c.destinataire_telephone,
        description=c.description,
        poids_kg=c.poids_kg,
        valeur_declaree=c.valeur_declaree,
        prix=c.prix,
        notes=c.notes,
    )


async def _row(db: AsyncSession, colis_id: int):
    row = (await db.execute(_base_query().where(Colis.id == colis_id))).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Colis introuvable")
    return row


async def _check_refs(db: AsyncSession, compagnie_id: int, voyage_id, port_depart_id, port_arrivee_id) -> None:
    if voyage_id is not None:
        owner = await db.scalar(
            select(Bateau.compagnie_id).join(ProgrammeVoyage, ProgrammeVoyage.bateau_id == Bateau.id).where(ProgrammeVoyage.id == voyage_id)
        )
        if owner != compagnie_id:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Ce voyage n'appartient pas à la compagnie")
    for pid in (port_depart_id, port_arrivee_id):
        if pid is not None and not await db.get(Port, pid):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Port introuvable")


async def _new_code(db: AsyncSession) -> str:
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(10):
        code = "COL-" + "".join(secrets.choice(alphabet) for _ in range(8))
        if not await db.scalar(select(Colis.id).where(Colis.code_suivi == code)):
            return code
    raise HTTPException(status_code=500, detail="Impossible de générer un code de suivi")


@router.get("")
async def list_colis(
    user: AdminUser,
    db: DB,
    compagnie_id: Optional[int] = None,
    statut: Optional[StatutColis] = None,
    voyage_id: Optional[int] = None,
    q: Optional[str] = None,
    page_no: int = Query(1, ge=1, alias="page"),
    page_size: int = Query(50, ge=1, le=200),
):
    scope = read_scope(user, compagnie_id)
    query = _base_query()
    if scope is not None:
        query = query.where(Colis.compagnie_id == scope)
    if statut:
        query = query.where(Colis.statut == statut)
    if voyage_id:
        query = query.where(Colis.voyage_id == voyage_id)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(
            or_(
                Colis.code_suivi.ilike(like),
                Colis.expediteur_nom.ilike(like),
                Colis.destinataire_nom.ilike(like),
                Colis.expediteur_telephone.ilike(like),
                Colis.destinataire_telephone.ilike(like),
            )
        )
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(query.order_by(Colis.date_creation.desc()).offset((page_no - 1) * page_size).limit(page_size))).all()
    return page([_out(r) for r in rows], total or 0, page_no, page_size)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ColisOut)
async def create_colis(payload: ColisCreate, user: AdminUser, db: DB):
    compagnie_id = write_company(user, payload.compagnie_id)
    if not await db.get(CompagnieBateau, compagnie_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compagnie introuvable")
    await _check_refs(db, compagnie_id, payload.voyage_id, payload.port_depart_id, payload.port_arrivee_id)
    colis = Colis(
        compagnie_id=compagnie_id,
        code_suivi=await _new_code(db),
        enregistre_par_id=user.id,
        statut=StatutColis.enregistre,
        **payload.model_dump(exclude={"compagnie_id"}),
    )
    db.add(colis)
    await db.commit()
    return _out(await _row(db, colis.id))


@router.put("/{colis_id}", response_model=ColisOut)
async def update_colis(colis_id: int, payload: ColisUpdate, user: AdminUser, db: DB):
    colis = await db.get(Colis, colis_id)
    if not colis:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Colis introuvable")
    ensure_owned(user, colis.compagnie_id)
    data = payload.model_dump(exclude_unset=True)
    await _check_refs(
        db,
        colis.compagnie_id,
        data.get("voyage_id"),
        data.get("port_depart_id"),
        data.get("port_arrivee_id"),
    )
    for key, value in data.items():
        setattr(colis, key, value)
    if data.get("statut") == StatutColis.livre and colis.date_livraison is None:
        colis.date_livraison = datetime.now(timezone.utc)
    await db.commit()
    return _out(await _row(db, colis.id))


@router.delete("/{colis_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_colis(colis_id: int, user: AdminUser, db: DB):
    colis = await db.get(Colis, colis_id)
    if not colis:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Colis introuvable")
    ensure_owned(user, colis.compagnie_id)
    if colis.statut not in (StatutColis.enregistre, StatutColis.annule):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Un colis déjà expédié ne peut pas être supprimé ; annulez-le")
    await db.delete(colis)
    await db.commit()


@public_router.get("/suivi/{code}", response_model=SuiviColis)
async def suivre_colis(code: str, db: DB):
    """Suivi public : statut et trajet, sans nom ni numéro de téléphone."""
    row = (await db.execute(_base_query().where(Colis.code_suivi == code.strip().upper()))).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aucun colis avec ce code")
    c, compagnie, dep, arr, vdate = row
    return SuiviColis(
        code_suivi=c.code_suivi,
        statut=c.statut,
        compagnie_nom=compagnie,
        port_depart_nom=dep,
        port_arrivee_nom=arr,
        voyage_date=vdate,
        date_creation=c.date_creation,
        date_livraison=c.date_livraison,
    )
