"""Tarifs saisonniers des routes et codes promo, par compagnie.

Inclut la vérification publique d'un code promo pour un départ, utilisée par
la page de réservation avant la confirmation.
"""
from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.database import get_db
from app.dependencies import get_admin_user
from app.models.compagnie import CompagnieBateau
from app.models.geographie import Port
from app.models.promotion import Promotion, TypeReduction
from app.models.route import Route, TarifSaisonnier, TypeSaison
from app.models.utilisateur import Utilisateur
from app.models.voyage import ProgrammeVoyage
from app.modules.admin.common import ensure_owned, page, read_scope, write_company
from app.services.tarification import calculer_remise, normaliser_code, prix_unitaire, trouver_promotion

router = APIRouter(prefix="/admin", tags=["Back-office : tarifs et promotions"])
public_router = APIRouter(prefix="/promotions", tags=["Promotions"])

AdminUser = Annotated[Utilisateur, Depends(get_admin_user)]
DB = Annotated[AsyncSession, Depends(get_db)]


# --------------------------------------------------------------------------- tarifs saisonniers

class TarifBase(BaseModel):
    type_saison: TypeSaison
    date_debut: date
    date_fin: date
    coefficient: float = Field(ge=0.1, le=5, description="1,2 = +20 % ; 0,9 = −10 %")

    @model_validator(mode="after")
    def _dates(self):
        if self.date_fin < self.date_debut:
            raise ValueError("La date de fin doit suivre la date de début")
        return self


class TarifCreate(TarifBase):
    route_id: int


class TarifUpdate(BaseModel):
    type_saison: Optional[TypeSaison] = None
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    coefficient: Optional[float] = Field(default=None, ge=0.1, le=5)


class TarifOut(TarifBase):
    id: int
    route_id: int
    compagnie_id: int
    compagnie_nom: Optional[str] = None
    trajet: str
    prix_base_route: float
    prix_saison: float


async def _route_for(db: AsyncSession, user: Utilisateur, route_id: int) -> Route:
    route = await db.get(Route, route_id)
    if not route:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Route introuvable")
    ensure_owned(user, route.compagnie_id)
    return route


async def _check_overlap(db: AsyncSession, route_id: int, debut: date, fin: date, exclude_id: Optional[int] = None) -> None:
    query = select(TarifSaisonnier.id).where(
        TarifSaisonnier.route_id == route_id,
        TarifSaisonnier.date_debut <= fin,
        TarifSaisonnier.date_fin >= debut,
    )
    if exclude_id:
        query = query.where(TarifSaisonnier.id != exclude_id)
    if await db.scalar(query.limit(1)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Une autre saison couvre déjà une partie de ces dates sur cette route")


async def _tarif_out(db: AsyncSession, t: TarifSaisonnier) -> TarifOut:
    route = await db.get(Route, t.route_id)
    dep = await db.get(Port, route.port_depart_id)
    arr = await db.get(Port, route.port_arrivee_id)
    comp = await db.get(CompagnieBateau, route.compagnie_id)
    return TarifOut(
        id=t.id, route_id=t.route_id, compagnie_id=route.compagnie_id, compagnie_nom=comp.nom if comp else None,
        trajet=f"{dep.nom if dep else '?'} → {arr.nom if arr else '?'}",
        prix_base_route=route.prix_base, prix_saison=round(route.prix_base * t.coefficient, 2),
        type_saison=t.type_saison, date_debut=t.date_debut, date_fin=t.date_fin, coefficient=t.coefficient,
    )


@router.get("/tarifs")
async def list_tarifs(
    user: AdminUser,
    db: DB,
    compagnie_id: Optional[int] = None,
    route_id: Optional[int] = None,
    page_no: int = Query(1, ge=1, alias="page"),
    page_size: int = Query(200, ge=1, le=500),
):
    scope = read_scope(user, compagnie_id)
    dep, arr = aliased(Port), aliased(Port)
    query = (
        select(TarifSaisonnier, Route, CompagnieBateau.nom, dep.nom, arr.nom)
        .join(Route, Route.id == TarifSaisonnier.route_id)
        .join(CompagnieBateau, CompagnieBateau.id == Route.compagnie_id)
        .join(dep, dep.id == Route.port_depart_id)
        .join(arr, arr.id == Route.port_arrivee_id)
    )
    if scope is not None:
        query = query.where(Route.compagnie_id == scope)
    if route_id:
        query = query.where(TarifSaisonnier.route_id == route_id)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(query.order_by(TarifSaisonnier.date_debut.desc()).offset((page_no - 1) * page_size).limit(page_size))).all()
    items = [
        TarifOut(
            id=t.id, route_id=t.route_id, compagnie_id=r.compagnie_id, compagnie_nom=c, trajet=f"{d} → {a}",
            prix_base_route=r.prix_base, prix_saison=round(r.prix_base * t.coefficient, 2),
            type_saison=t.type_saison, date_debut=t.date_debut, date_fin=t.date_fin, coefficient=t.coefficient,
        )
        for t, r, c, d, a in rows
    ]
    return page(items, total or 0, page_no, page_size)


@router.post("/tarifs", status_code=status.HTTP_201_CREATED, response_model=TarifOut)
async def create_tarif(payload: TarifCreate, user: AdminUser, db: DB):
    route = await _route_for(db, user, payload.route_id)
    await _check_overlap(db, route.id, payload.date_debut, payload.date_fin)
    tarif = TarifSaisonnier(**payload.model_dump())
    db.add(tarif)
    await db.commit()
    await db.refresh(tarif)
    return await _tarif_out(db, tarif)


@router.put("/tarifs/{tarif_id}", response_model=TarifOut)
async def update_tarif(tarif_id: int, payload: TarifUpdate, user: AdminUser, db: DB):
    tarif = await db.get(TarifSaisonnier, tarif_id)
    if not tarif:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saison introuvable")
    await _route_for(db, user, tarif.route_id)
    data = payload.model_dump(exclude_unset=True)
    debut = data.get("date_debut", tarif.date_debut)
    fin = data.get("date_fin", tarif.date_fin)
    if fin < debut:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="La date de fin doit suivre la date de début")
    await _check_overlap(db, tarif.route_id, debut, fin, exclude_id=tarif.id)
    for key, value in data.items():
        setattr(tarif, key, value)
    await db.commit()
    await db.refresh(tarif)
    return await _tarif_out(db, tarif)


@router.delete("/tarifs/{tarif_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tarif(tarif_id: int, user: AdminUser, db: DB):
    tarif = await db.get(TarifSaisonnier, tarif_id)
    if not tarif:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saison introuvable")
    await _route_for(db, user, tarif.route_id)
    await db.delete(tarif)
    await db.commit()


# --------------------------------------------------------------------------- promotions

class PromotionBase(BaseModel):
    code_promo: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_-]+$")
    description: Optional[str] = Field(default=None, max_length=1000)
    type_reduction: TypeReduction
    valeur_reduction: float = Field(gt=0)
    date_debut: date
    date_fin: date
    actif: bool = True
    nombre_utilisations_max: Optional[int] = Field(default=None, ge=1)

    @field_validator("code_promo")
    @classmethod
    def _upper(cls, v: str) -> str:
        return normaliser_code(v)

    @model_validator(mode="after")
    def _coherence(self):
        if self.date_fin < self.date_debut:
            raise ValueError("La date de fin doit suivre la date de début")
        if self.type_reduction == TypeReduction.pourcentage and self.valeur_reduction > 100:
            raise ValueError("Une réduction en pourcentage ne peut pas dépasser 100")
        return self


class PromotionCreate(PromotionBase):
    compagnie_id: Optional[int] = None


class PromotionUpdate(BaseModel):
    code_promo: Optional[str] = Field(default=None, min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_-]+$")
    description: Optional[str] = Field(default=None, max_length=1000)
    type_reduction: Optional[TypeReduction] = None
    valeur_reduction: Optional[float] = Field(default=None, gt=0)
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    actif: Optional[bool] = None
    nombre_utilisations_max: Optional[int] = Field(default=None, ge=1)


class PromotionOut(PromotionBase):
    id: int
    compagnie_id: int
    compagnie_nom: Optional[str] = None
    nombre_utilisations: int


def _promo_out(p: Promotion, compagnie_nom: Optional[str]) -> PromotionOut:
    return PromotionOut.model_construct(
        id=p.id, compagnie_id=p.compagnie_id, compagnie_nom=compagnie_nom,
        code_promo=p.code_promo, description=p.description, type_reduction=p.type_reduction,
        valeur_reduction=p.valeur_reduction, date_debut=p.date_debut, date_fin=p.date_fin, actif=p.actif,
        nombre_utilisations_max=p.nombre_utilisations_max, nombre_utilisations=p.nombre_utilisations or 0,
    )


async def _code_taken(db: AsyncSession, code: str, exclude_id: Optional[int] = None) -> None:
    query = select(Promotion.id).where(Promotion.code_promo == code)
    if exclude_id:
        query = query.where(Promotion.id != exclude_id)
    if await db.scalar(query):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce code promo existe déjà")


@router.get("/promotions")
async def list_promotions(
    user: AdminUser,
    db: DB,
    compagnie_id: Optional[int] = None,
    page_no: int = Query(1, ge=1, alias="page"),
    page_size: int = Query(200, ge=1, le=500),
):
    scope = read_scope(user, compagnie_id)
    query = select(Promotion, CompagnieBateau.nom).join(CompagnieBateau, CompagnieBateau.id == Promotion.compagnie_id)
    if scope is not None:
        query = query.where(Promotion.compagnie_id == scope)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(query.order_by(Promotion.date_fin.desc()).offset((page_no - 1) * page_size).limit(page_size))).all()
    return page([_promo_out(p, c) for p, c in rows], total or 0, page_no, page_size)


@router.post("/promotions", status_code=status.HTTP_201_CREATED, response_model=PromotionOut)
async def create_promotion(payload: PromotionCreate, user: AdminUser, db: DB):
    compagnie_id = write_company(user, payload.compagnie_id)
    compagnie = await db.get(CompagnieBateau, compagnie_id)
    if not compagnie:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compagnie introuvable")
    await _code_taken(db, payload.code_promo)
    promo = Promotion(compagnie_id=compagnie_id, nombre_utilisations=0, **payload.model_dump(exclude={"compagnie_id"}))
    db.add(promo)
    await db.commit()
    await db.refresh(promo)
    return _promo_out(promo, compagnie.nom)


@router.put("/promotions/{promotion_id}", response_model=PromotionOut)
async def update_promotion(promotion_id: int, payload: PromotionUpdate, user: AdminUser, db: DB):
    promo = await db.get(Promotion, promotion_id)
    if not promo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Promotion introuvable")
    ensure_owned(user, promo.compagnie_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("code_promo"):
        data["code_promo"] = normaliser_code(data["code_promo"])
        await _code_taken(db, data["code_promo"], exclude_id=promo.id)
    merged = {
        "code_promo": promo.code_promo, "description": promo.description, "type_reduction": promo.type_reduction,
        "valeur_reduction": promo.valeur_reduction, "date_debut": promo.date_debut, "date_fin": promo.date_fin,
        "actif": promo.actif, "nombre_utilisations_max": promo.nombre_utilisations_max, **data,
    }
    try:
        PromotionBase(**merged)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc).split("\n")[-1].strip()) from exc
    for key, value in data.items():
        setattr(promo, key, value)
    await db.commit()
    await db.refresh(promo)
    compagnie = await db.get(CompagnieBateau, promo.compagnie_id)
    return _promo_out(promo, compagnie.nom if compagnie else None)


@router.delete("/promotions/{promotion_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_promotion(promotion_id: int, user: AdminUser, db: DB):
    promo = await db.get(Promotion, promotion_id)
    if not promo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Promotion introuvable")
    ensure_owned(user, promo.compagnie_id)
    await db.delete(promo)
    await db.commit()


# --------------------------------------------------------------------------- vérification publique

class VerificationPromo(BaseModel):
    code_promo: str
    type_reduction: TypeReduction
    valeur_reduction: float
    description: Optional[str] = None
    prix_unitaire: float
    montant_estime: float
    remise: float
    montant_apres_remise: float


@public_router.get("/verifier", response_model=VerificationPromo)
async def verifier_code(
    db: DB,
    code: str = Query(min_length=1, max_length=50),
    voyage_id: int = Query(...),
    montant: Optional[float] = Query(default=None, ge=0, description="Montant estimé de la réservation"),
):
    """Dit si un code est valable pour ce départ et la remise qu'il donne. Ne consomme pas le code."""
    voyage = await db.get(ProgrammeVoyage, voyage_id)
    if not voyage:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voyage introuvable")
    promo = await trouver_promotion(db, code, voyage)
    unit = await prix_unitaire(db, voyage)
    base = montant if montant is not None else unit
    remise = calculer_remise(promo, base)
    return VerificationPromo(
        code_promo=promo.code_promo, type_reduction=promo.type_reduction, valeur_reduction=promo.valeur_reduction,
        description=promo.description, prix_unitaire=unit, montant_estime=round(base, 2),
        remise=remise.montant_remise, montant_apres_remise=remise.montant_final,
    )
