"""Routes (lignes) et départs programmés, par compagnie.

Un admin compagnie ne gère que sa compagnie ; un super admin choisit la
compagnie à la création. Un départ qui a déjà des réservations ne peut pas
être supprimé : on l'annule, ce qui garde la trace pour les clients.
"""
from datetime import datetime, timedelta
from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.database import get_db
from app.dependencies import get_admin_user
from app.models.compagnie import Bateau, CompagnieBateau
from app.models.geographie import Port
from app.models.reservation import Reservation
from app.models.route import Route
from app.models.utilisateur import Utilisateur
from app.models.voyage import ProgrammeVoyage, StatutVoyage
from app.modules.admin.common import ensure_owned, page, read_scope, write_company
from app.services.notifications import notifier_passagers

router = APIRouter(prefix="/admin", tags=["Back-office : programmation"])

AdminUser = Annotated[Utilisateur, Depends(get_admin_user)]
DB = Annotated[AsyncSession, Depends(get_db)]


# --------------------------------------------------------------------------- routes

class RouteBase(BaseModel):
    port_depart_id: int
    port_arrivee_id: int
    prix_base: float = Field(gt=0)
    distance_milles: Optional[float] = Field(default=None, ge=0)
    duree_estimative: Optional[int] = Field(default=None, ge=1, le=7 * 24 * 60, description="Durée en minutes")

    @model_validator(mode="after")
    def _ports_differents(self):
        if self.port_depart_id == self.port_arrivee_id:
            raise ValueError("Le port d'arrivée doit être différent du port de départ")
        return self


class RouteCreate(RouteBase):
    compagnie_id: Optional[int] = None


class RouteUpdate(BaseModel):
    port_depart_id: Optional[int] = None
    port_arrivee_id: Optional[int] = None
    prix_base: Optional[float] = Field(default=None, gt=0)
    distance_milles: Optional[float] = Field(default=None, ge=0)
    duree_estimative: Optional[int] = Field(default=None, ge=1, le=7 * 24 * 60)


class RouteOut(BaseModel):
    id: int
    compagnie_id: int
    compagnie_nom: Optional[str] = None
    port_depart_id: int
    port_depart_nom: Optional[str] = None
    port_arrivee_id: int
    port_arrivee_nom: Optional[str] = None
    prix_base: float
    distance_milles: Optional[float] = None
    duree_estimative: Optional[int] = None
    nombre_voyages: int = 0


async def _check_ports(db: AsyncSession, *port_ids: int) -> None:
    for pid in port_ids:
        if pid is not None and not await db.get(Port, pid):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Port {pid} introuvable")


async def _route_out(db: AsyncSession, r: Route) -> RouteOut:
    dep = await db.get(Port, r.port_depart_id)
    arr = await db.get(Port, r.port_arrivee_id)
    comp = await db.get(CompagnieBateau, r.compagnie_id)
    count = await db.scalar(select(func.count(ProgrammeVoyage.id)).where(ProgrammeVoyage.route_id == r.id))
    return RouteOut(
        id=r.id, compagnie_id=r.compagnie_id, compagnie_nom=comp.nom if comp else None,
        port_depart_id=r.port_depart_id, port_depart_nom=dep.nom if dep else None,
        port_arrivee_id=r.port_arrivee_id, port_arrivee_nom=arr.nom if arr else None,
        prix_base=r.prix_base, distance_milles=r.distance_milles, duree_estimative=r.duree_estimative,
        nombre_voyages=count or 0,
    )


@router.get("/routes")
async def list_routes(
    user: AdminUser,
    db: DB,
    compagnie_id: Optional[int] = None,
    page_no: int = Query(1, ge=1, alias="page"),
    page_size: int = Query(100, ge=1, le=500),
):
    scope = read_scope(user, compagnie_id)
    dep, arr = aliased(Port), aliased(Port)
    voyages = (
        select(ProgrammeVoyage.route_id, func.count(ProgrammeVoyage.id).label("n"))
        .group_by(ProgrammeVoyage.route_id).subquery()
    )
    query = (
        select(Route, CompagnieBateau.nom, dep.nom, arr.nom, func.coalesce(voyages.c.n, 0))
        .join(CompagnieBateau, CompagnieBateau.id == Route.compagnie_id)
        .join(dep, dep.id == Route.port_depart_id)
        .join(arr, arr.id == Route.port_arrivee_id)
        .outerjoin(voyages, voyages.c.route_id == Route.id)
    )
    if scope is not None:
        query = query.where(Route.compagnie_id == scope)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(query.order_by(dep.nom, arr.nom).offset((page_no - 1) * page_size).limit(page_size))).all()
    items = [
        RouteOut(
            id=r.id, compagnie_id=r.compagnie_id, compagnie_nom=c,
            port_depart_id=r.port_depart_id, port_depart_nom=d,
            port_arrivee_id=r.port_arrivee_id, port_arrivee_nom=a,
            prix_base=r.prix_base, distance_milles=r.distance_milles, duree_estimative=r.duree_estimative,
            nombre_voyages=n,
        )
        for r, c, d, a, n in rows
    ]
    return page(items, total or 0, page_no, page_size)


@router.post("/routes", status_code=status.HTTP_201_CREATED, response_model=RouteOut)
async def create_route(payload: RouteCreate, user: AdminUser, db: DB):
    compagnie_id = write_company(user, payload.compagnie_id)
    if not await db.get(CompagnieBateau, compagnie_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compagnie introuvable")
    await _check_ports(db, payload.port_depart_id, payload.port_arrivee_id)
    exists = await db.scalar(select(Route.id).where(
        Route.compagnie_id == compagnie_id,
        Route.port_depart_id == payload.port_depart_id,
        Route.port_arrivee_id == payload.port_arrivee_id,
    ))
    if exists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cette route existe déjà pour la compagnie")
    route = Route(compagnie_id=compagnie_id, **payload.model_dump(exclude={"compagnie_id"}))
    db.add(route)
    await db.commit()
    await db.refresh(route)
    return await _route_out(db, route)


@router.put("/routes/{route_id}", response_model=RouteOut)
async def update_route(route_id: int, payload: RouteUpdate, user: AdminUser, db: DB):
    route = await db.get(Route, route_id)
    if not route:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Route introuvable")
    ensure_owned(user, route.compagnie_id)
    data = payload.model_dump(exclude_unset=True)
    await _check_ports(db, data.get("port_depart_id"), data.get("port_arrivee_id"))
    dep = data.get("port_depart_id", route.port_depart_id)
    arr = data.get("port_arrivee_id", route.port_arrivee_id)
    if dep == arr:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Le port d'arrivée doit être différent du port de départ")
    for key, value in data.items():
        setattr(route, key, value)
    await db.commit()
    await db.refresh(route)
    return await _route_out(db, route)


@router.delete("/routes/{route_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_route(route_id: int, user: AdminUser, db: DB):
    route = await db.get(Route, route_id)
    if not route:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Route introuvable")
    ensure_owned(user, route.compagnie_id)
    used = await db.scalar(select(func.count(ProgrammeVoyage.id)).where(ProgrammeVoyage.route_id == route.id))
    if used:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Des départs utilisent cette route : supprimez-les ou rattachez-les à une autre route d'abord")
    await db.delete(route)
    await db.commit()


# --------------------------------------------------------------------------- départs

class VoyageCreate(BaseModel):
    compagnie_id: Optional[int] = None
    bateau_id: int
    route_id: Optional[int] = None
    port_depart_id: Optional[int] = None
    port_arrivee_id: Optional[int] = None
    date_depart_programme: datetime
    date_arrivee_programmee: Optional[datetime] = None
    prix_base: Optional[float] = Field(default=None, gt=0)
    prix_promotionnel: Optional[float] = Field(default=None, gt=0)
    places_disponibles_passagers: Optional[int] = Field(default=None, ge=1)
    places_disponibles_vehicules: Optional[int] = Field(default=None, ge=0)
    capitaine_nom: Optional[str] = Field(default=None, max_length=200)
    equipage_nombre: Optional[int] = Field(default=None, ge=0)
    remarques: Optional[str] = Field(default=None, max_length=2000)
    occurrences: int = Field(default=1, ge=1, le=60, description="Nombre de départs à créer")
    intervalle_jours: int = Field(default=7, ge=1, le=31, description="Jours entre deux départs répétés")


class VoyageUpdate(BaseModel):
    bateau_id: Optional[int] = None
    route_id: Optional[int] = None
    date_depart_programme: Optional[datetime] = None
    date_arrivee_programmee: Optional[datetime] = None
    prix_base: Optional[float] = Field(default=None, gt=0)
    prix_promotionnel: Optional[float] = Field(default=None, gt=0)
    places_disponibles_passagers: Optional[int] = Field(default=None, ge=1)
    places_disponibles_vehicules: Optional[int] = Field(default=None, ge=0)
    statut: Optional[StatutVoyage] = None
    capitaine_nom: Optional[str] = Field(default=None, max_length=200)
    equipage_nombre: Optional[int] = Field(default=None, ge=0)
    remarques: Optional[str] = Field(default=None, max_length=2000)
    retard_motif: Optional[str] = Field(default=None, max_length=2000)
    annulation_motif: Optional[str] = Field(default=None, max_length=2000)


class VoyageOut(BaseModel):
    id: int
    compagnie_id: int
    bateau_id: int
    route_id: Optional[int] = None
    port_depart_id: int
    port_arrivee_id: int
    date_depart_programme: datetime
    date_arrivee_programmee: datetime
    prix_base: float
    prix_promotionnel: Optional[float] = None
    statut: StatutVoyage
    places_disponibles_passagers: int
    places_disponibles_vehicules: int
    places_vendues_passagers: int
    places_vendues_vehicules: int
    capitaine_nom: Optional[str] = None
    equipage_nombre: Optional[int] = None
    remarques: Optional[str] = None
    retard_motif: Optional[str] = None
    annulation_motif: Optional[str] = None


async def _owned_bateau(db: AsyncSession, bateau_id: int, compagnie_id: int) -> Bateau:
    bateau = await db.get(Bateau, bateau_id)
    if not bateau or bateau.compagnie_id != compagnie_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Ce bateau n'appartient pas à la compagnie")
    return bateau


async def _owned_route(db: AsyncSession, route_id: int, compagnie_id: int) -> Route:
    route = await db.get(Route, route_id)
    if not route or route.compagnie_id != compagnie_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cette route n'appartient pas à la compagnie")
    return route


def _check_dates(depart: datetime, arrivee: datetime) -> None:
    if arrivee <= depart:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="L'arrivée doit être après le départ")


def _check_promo(prix_base: float, promo: Optional[float]) -> None:
    if promo is not None and promo >= prix_base:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Le prix promotionnel doit être inférieur au prix de base")


@router.post("/voyages", status_code=status.HTTP_201_CREATED, response_model=List[VoyageOut])
async def create_voyages(payload: VoyageCreate, user: AdminUser, db: DB):
    """Programme un départ, ou une série de départs répétés à intervalle fixe."""
    compagnie_id = write_company(user, payload.compagnie_id)
    if not await db.get(CompagnieBateau, compagnie_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compagnie introuvable")
    bateau = await _owned_bateau(db, payload.bateau_id, compagnie_id)
    if bateau.en_maintenance:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Ce bateau est en maintenance")

    route = await _owned_route(db, payload.route_id, compagnie_id) if payload.route_id else None
    port_depart_id = route.port_depart_id if route else payload.port_depart_id
    port_arrivee_id = route.port_arrivee_id if route else payload.port_arrivee_id
    if not port_depart_id or not port_arrivee_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choisissez une route ou les deux ports")
    if port_depart_id == port_arrivee_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Le port d'arrivée doit être différent du port de départ")
    await _check_ports(db, port_depart_id, port_arrivee_id)

    depart = payload.date_depart_programme
    if payload.date_arrivee_programmee:
        duree = payload.date_arrivee_programmee - depart
    elif route and route.duree_estimative:
        duree = timedelta(minutes=route.duree_estimative)
    else:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Indiquez l'heure d'arrivée")
    _check_dates(depart, depart + duree)

    prix_base = payload.prix_base or (route.prix_base if route else None)
    if not prix_base:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Indiquez le prix de base")
    _check_promo(prix_base, payload.prix_promotionnel)

    places_pax = payload.places_disponibles_passagers or bateau.capacite_passagers
    if places_pax > bateau.capacite_passagers:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Le bateau ne prend que {bateau.capacite_passagers} passagers")
    places_veh = payload.places_disponibles_vehicules if payload.places_disponibles_vehicules is not None else (bateau.capacite_vehicules or 0)

    created: list[ProgrammeVoyage] = []
    for i in range(payload.occurrences):
        start = depart + timedelta(days=i * payload.intervalle_jours)
        voyage = ProgrammeVoyage(
            compagnie_id=compagnie_id,
            bateau_id=bateau.id,
            route_id=route.id if route else None,
            port_depart_id=port_depart_id,
            port_arrivee_id=port_arrivee_id,
            date_depart_programme=start,
            date_arrivee_programmee=start + duree,
            prix_base=prix_base,
            prix_promotionnel=payload.prix_promotionnel,
            statut=StatutVoyage.programme,
            places_disponibles_passagers=places_pax,
            places_disponibles_vehicules=places_veh,
            places_vendues_passagers=0,
            places_vendues_vehicules=0,
            capitaine_nom=payload.capitaine_nom,
            equipage_nombre=payload.equipage_nombre,
            remarques=payload.remarques,
        )
        db.add(voyage)
        created.append(voyage)
    await db.commit()
    for v in created:
        await db.refresh(v)
    return [VoyageOut.model_validate(v, from_attributes=True) for v in created]


@router.get("/voyages/{voyage_id}", response_model=VoyageOut)
async def get_voyage(voyage_id: int, user: AdminUser, db: DB):
    voyage = await db.get(ProgrammeVoyage, voyage_id)
    if not voyage:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Départ introuvable")
    ensure_owned(user, voyage.compagnie_id)
    return VoyageOut.model_validate(voyage, from_attributes=True)


@router.put("/voyages/{voyage_id}", response_model=VoyageOut)
async def update_voyage(voyage_id: int, payload: VoyageUpdate, user: AdminUser, db: DB):
    voyage = await db.get(ProgrammeVoyage, voyage_id)
    if not voyage:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Départ introuvable")
    ensure_owned(user, voyage.compagnie_id)
    data = payload.model_dump(exclude_unset=True)
    previous_status = voyage.statut

    if data.get("bateau_id") is not None:
        bateau = await _owned_bateau(db, data["bateau_id"], voyage.compagnie_id)
    else:
        bateau = await db.get(Bateau, voyage.bateau_id)
    if "route_id" in data:
        if data["route_id"] is not None:
            route = await _owned_route(db, data["route_id"], voyage.compagnie_id)
            data["port_depart_id"] = route.port_depart_id
            data["port_arrivee_id"] = route.port_arrivee_id

    depart = data.get("date_depart_programme", voyage.date_depart_programme)
    arrivee = data.get("date_arrivee_programmee", voyage.date_arrivee_programmee)
    if "date_depart_programme" in data and "date_arrivee_programmee" not in data:
        # Garde la même durée quand seule l'heure de départ change.
        arrivee = depart + (voyage.date_arrivee_programmee - voyage.date_depart_programme)
        data["date_arrivee_programmee"] = arrivee
    _check_dates(depart, arrivee)

    prix_base = data.get("prix_base", voyage.prix_base)
    _check_promo(prix_base, data.get("prix_promotionnel", voyage.prix_promotionnel))

    pax = data.get("places_disponibles_passagers")
    if pax is not None:
        if pax < voyage.places_vendues_passagers:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{voyage.places_vendues_passagers} places sont déjà vendues")
        if bateau and pax > bateau.capacite_passagers:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Le bateau ne prend que {bateau.capacite_passagers} passagers")
    veh = data.get("places_disponibles_vehicules")
    if veh is not None and veh < voyage.places_vendues_vehicules:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{voyage.places_vendues_vehicules} places véhicule sont déjà vendues")

    new_status = data.get("statut")
    if new_status == StatutVoyage.annule and not (data.get("annulation_motif") or voyage.annulation_motif):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Indiquez le motif de l'annulation")
    if new_status == StatutVoyage.retarde and not (data.get("retard_motif") or voyage.retard_motif):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Indiquez le motif du retard")
    if previous_status in (StatutVoyage.annule, StatutVoyage.termine) and new_status and new_status != previous_status:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce départ est clos et ne peut plus changer de statut")

    previous_depart = voyage.date_depart_programme
    for key, value in data.items():
        setattr(voyage, key, value)
    await _prevenir_passagers(db, voyage, previous_status, previous_depart)
    await db.commit()
    await db.refresh(voyage)
    return VoyageOut.model_validate(voyage, from_attributes=True)


async def _prevenir_passagers(db: AsyncSession, voyage: ProgrammeVoyage, previous_status: StatutVoyage, previous_depart: datetime) -> None:
    """Prévient les passagers d'un retard, d'une annulation ou d'un changement d'horaire."""
    dep = await db.get(Port, voyage.port_depart_id)
    arr = await db.get(Port, voyage.port_arrivee_id)
    trajet = f"{dep.nom if dep else '?'} → {arr.nom if arr else '?'}"
    quand = voyage.date_depart_programme.strftime("%d/%m/%Y à %H:%M")
    if voyage.statut != previous_status and voyage.statut == StatutVoyage.annule:
        await notifier_passagers(db, voyage.id, f"Traversée annulée : {trajet}",
                                 f"Le départ du {quand} est annulé. Motif : {voyage.annulation_motif}. Contactez la compagnie pour le remboursement ou un autre départ.")
    elif voyage.statut != previous_status and voyage.statut == StatutVoyage.retarde:
        await notifier_passagers(db, voyage.id, f"Retard : {trajet}",
                                 f"Le départ prévu le {quand} est retardé. Motif : {voyage.retard_motif}.")
    elif _naive(voyage.date_depart_programme) != _naive(previous_depart):
        await notifier_passagers(db, voyage.id, f"Nouvel horaire : {trajet}",
                                 f"Votre traversée part désormais le {quand}.")


def _naive(d: datetime) -> datetime:
    return d.replace(tzinfo=None) if d.tzinfo else d


@router.delete("/voyages/{voyage_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_voyage(voyage_id: int, user: AdminUser, db: DB):
    voyage = await db.get(ProgrammeVoyage, voyage_id)
    if not voyage:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Départ introuvable")
    ensure_owned(user, voyage.compagnie_id)
    has_resa = await db.scalar(select(func.count(Reservation.id)).where(Reservation.voyage_id == voyage.id))
    if has_resa:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce départ a des réservations : annulez-le plutôt que de le supprimer")
    await db.delete(voyage)
    await db.commit()
