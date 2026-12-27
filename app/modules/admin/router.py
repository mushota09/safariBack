"""Lecture back-office (admin compagnie et super admin).

Chaque liste est limitée à la compagnie du compte connecté. Un super admin
voit tout, ou une seule compagnie avec le paramètre ``compagnie_id``.
"""
from datetime import datetime
from math import ceil
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.dependencies import get_admin_user, get_staff_user
from app.models.compagnie import Bateau, CompagnieBateau
from app.models.paiement import ModePaiement, Paiement, StatutPaiement
from app.models.reservation import Reservation, StatutReservation
from app.models.utilisateur import Utilisateur
from app.models.voyage import ProgrammeVoyage, StatutVoyage

router = APIRouter(prefix="/admin", tags=["Back-office"])

AdminUser = Annotated[Utilisateur, Depends(get_admin_user)]
StaffUser = Annotated[Utilisateur, Depends(get_staff_user)]
DB = Annotated[AsyncSession, Depends(get_db)]


def _is_super(user: Utilisateur) -> bool:
    role = getattr(user.role, "value", user.role)
    return bool(user.is_superuser or role == "super_admin")


def _scope(user: Utilisateur, compagnie_id: Optional[int]) -> Optional[int]:
    """Compagnie à filtrer, ou None pour toutes (super admin seulement)."""
    if _is_super(user):
        return compagnie_id
    if user.compagnie_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin user not associated with any company")
    return user.compagnie_id


def _page(items: list, total: int, page: int, page_size: int) -> dict:
    pages = max(1, ceil(total / page_size)) if page_size else 1
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": pages,
        "has_next": page < pages,
        "has_prev": page > 1,
    }


def _enum(value):
    return getattr(value, "value", value)


def _voyage_dict(v: ProgrammeVoyage | None) -> dict | None:
    if v is None:
        return None
    return {
        "id": v.id,
        "date_depart": v.date_depart_programme,
        "date_arrivee": v.date_arrivee_programmee,
        "statut": _enum(v.statut),
        "port_depart": v.port_depart.nom if v.port_depart else None,
        "port_arrivee": v.port_arrivee.nom if v.port_arrivee else None,
        "bateau": v.bateau.nom if v.bateau else None,
        "compagnie": v.compagnie.nom if v.compagnie else None,
        "compagnie_id": v.compagnie_id,
    }


def _client_dict(u: Utilisateur | None) -> dict | None:
    if u is None:
        return None
    return {"id": u.id, "nom": u.nom_complet or u.username, "email": u.email, "telephone": u.numero_telephone}


def _reservation_dict(r: Reservation, details: bool = False) -> dict:
    paiement = r.paiement
    data = {
        "id": r.id,
        "reference": r.reference_reservation,
        "date_reservation": r.date_reservation,
        "date_expiration_paiement": r.date_expiration_paiement,
        "statut": _enum(r.statut_reservation),
        "type": _enum(r.type_reservation),
        "montant_total": r.montant_total,
        "nombre_passagers": r.nombre_passagers,
        "vehicule_inclus": r.vehicule_inclus,
        "client": _client_dict(r.utilisateur),
        "voyage": _voyage_dict(r.voyage),
        "paiement": {
            "id": paiement.id,
            "statut": _enum(paiement.statut),
            "mode": _enum(paiement.mode_paiement),
            "reference": paiement.reference_transaction,
            "date": paiement.date_paiement,
        } if paiement else None,
        "embarque": bool(r.ticket.embarque) if r.ticket else False,
        "numero_ticket": r.ticket.numero_ticket if r.ticket else None,
    }
    if details:
        data["passagers"] = [
            {"id": p.id, "nom_complet": p.nom_complet, "email": p.email, "telephone": p.telephone,
             "chambre_id": p.chambre_id, "lit_id": p.lit_id, "is_principal": p.is_principal}
            for p in r.passagers_details
        ]
        data["vehicules"] = [
            {"id": v.id, "type_vehicule": _enum(v.type_vehicule), "immatriculation": v.immatriculation,
             "marque": v.marque, "modele": v.modele, "couleur": v.couleur}
            for v in r.vehicules_details
        ]
        data["raison_annulation"] = r.raison_annulation
        data["frais_annulation"] = r.frais_annulation
    return data


_VOYAGE_LOAD = (
    selectinload(ProgrammeVoyage.port_depart),
    selectinload(ProgrammeVoyage.port_arrivee),
    selectinload(ProgrammeVoyage.bateau),
    selectinload(ProgrammeVoyage.compagnie),
)


def _reservation_query():
    return select(Reservation).join(ProgrammeVoyage, Reservation.voyage_id == ProgrammeVoyage.id).options(
        selectinload(Reservation.utilisateur),
        selectinload(Reservation.paiement),
        selectinload(Reservation.ticket),
        selectinload(Reservation.voyage).options(*_VOYAGE_LOAD),
    )


@router.get("/reservations")
async def list_reservations(
    user: StaffUser,
    db: DB,
    compagnie_id: Optional[int] = None,
    voyage_id: Optional[int] = None,
    statut: Optional[StatutReservation] = None,
    q: Optional[str] = Query(None, description="Référence, nom, email ou téléphone du client"),
    date_min: Optional[datetime] = None,
    date_max: Optional[datetime] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    """Réservations de la compagnie, les plus récentes d'abord."""
    scope = _scope(user, compagnie_id)
    filters = []
    if scope is not None:
        filters.append(ProgrammeVoyage.compagnie_id == scope)
    if voyage_id:
        filters.append(Reservation.voyage_id == voyage_id)
    if statut:
        filters.append(Reservation.statut_reservation == statut)
    if date_min:
        filters.append(ProgrammeVoyage.date_depart_programme >= date_min)
    if date_max:
        filters.append(ProgrammeVoyage.date_depart_programme <= date_max)
    query = _reservation_query()
    if q:
        like = f"%{q.strip()}%"
        query = query.join(Utilisateur, Reservation.utilisateur_id == Utilisateur.id)
        filters.append(or_(
            Reservation.reference_reservation.ilike(like),
            Utilisateur.nom_complet.ilike(like),
            Utilisateur.email.ilike(like),
            Utilisateur.numero_telephone.ilike(like),
        ))
    if filters:
        query = query.where(and_(*filters))

    total = (await db.execute(select(func.count()).select_from(query.order_by(None).subquery()))).scalar_one()
    rows = (await db.execute(
        query.order_by(Reservation.date_reservation.desc()).offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()
    return _page([_reservation_dict(r) for r in rows], total, page, page_size)


@router.get("/reservations/{reservation_id}")
async def get_reservation(reservation_id: int, user: StaffUser, db: DB):
    """Détail d'une réservation (passagers et véhicules)."""
    query = _reservation_query().where(Reservation.id == reservation_id).options(
        selectinload(Reservation.passagers_details),
        selectinload(Reservation.vehicules_details),
    )
    r = (await db.execute(query)).scalar_one_or_none()
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")
    scope = _scope(user, None)
    if scope is not None and r.voyage and r.voyage.compagnie_id != scope:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")
    return _reservation_dict(r, details=True)


@router.get("/reservations/{reservation_id}/billet.pdf")
async def get_reservation_ticket_pdf(reservation_id: int, user: StaffUser, db: DB):
    """Réimpression du billet au guichet (réservation de la compagnie du compte)."""
    from fastapi.responses import Response

    from app.services.billet_pdf import billet_pdf

    r = (await db.execute(select(Reservation).options(selectinload(Reservation.voyage)).where(Reservation.id == reservation_id))).scalar_one_or_none()
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")
    scope = _scope(user, None)
    if scope is not None and r.voyage and r.voyage.compagnie_id != scope:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")
    pdf = await billet_pdf(db, r)
    if pdf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pas de billet : la réservation n'est pas payée")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="billet-{r.reference_reservation}.pdf"', "Cache-Control": "no-store"},
    )


@router.get("/paiements")
async def list_paiements(
    user: AdminUser,
    db: DB,
    compagnie_id: Optional[int] = None,
    statut: Optional[StatutPaiement] = None,
    mode: Optional[ModePaiement] = None,
    q: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    """Paiements de la compagnie, les plus récents d'abord."""
    scope = _scope(user, compagnie_id)
    query = (
        select(Paiement)
        .join(Reservation, Paiement.reservation_id == Reservation.id)
        .join(ProgrammeVoyage, Reservation.voyage_id == ProgrammeVoyage.id)
        .options(
            selectinload(Paiement.reservation).options(
                selectinload(Reservation.utilisateur),
                selectinload(Reservation.voyage).options(*_VOYAGE_LOAD),
            )
        )
    )
    filters = []
    if scope is not None:
        filters.append(ProgrammeVoyage.compagnie_id == scope)
    if statut:
        filters.append(Paiement.statut == statut)
    if mode:
        filters.append(Paiement.mode_paiement == mode)
    if q:
        like = f"%{q.strip()}%"
        filters.append(or_(Paiement.reference_transaction.ilike(like), Reservation.reference_reservation.ilike(like)))
    if filters:
        query = query.where(and_(*filters))

    total = (await db.execute(select(func.count()).select_from(query.order_by(None).subquery()))).scalar_one()
    rows = (await db.execute(
        query.order_by(Paiement.id.desc()).offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()
    items = [
        {
            "id": p.id,
            "reference": p.reference_transaction,
            "montant": p.montant,
            "mode": _enum(p.mode_paiement),
            "statut": _enum(p.statut),
            "date": p.date_paiement,
            "telephone_mobile": p.telephone_mobile,
            "operateur_mobile": p.operateur_mobile,
            "message_erreur": p.message_erreur,
            "reservation": {
                "id": p.reservation.id,
                "reference": p.reservation.reference_reservation,
            } if p.reservation else None,
            "client": _client_dict(p.reservation.utilisateur) if p.reservation else None,
            "voyage": _voyage_dict(p.reservation.voyage) if p.reservation else None,
        }
        for p in rows
    ]
    return _page(items, total, page, page_size)


@router.get("/voyages")
async def list_voyages(
    user: StaffUser,
    db: DB,
    compagnie_id: Optional[int] = None,
    statut: Optional[StatutVoyage] = None,
    date_min: Optional[datetime] = None,
    date_max: Optional[datetime] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    """Programme des voyages de la compagnie avec leur remplissage."""
    scope = _scope(user, compagnie_id)
    query = select(ProgrammeVoyage).options(*_VOYAGE_LOAD)
    filters = []
    if scope is not None:
        filters.append(ProgrammeVoyage.compagnie_id == scope)
    if statut:
        filters.append(ProgrammeVoyage.statut == statut)
    if date_min:
        filters.append(ProgrammeVoyage.date_depart_programme >= date_min)
    if date_max:
        filters.append(ProgrammeVoyage.date_depart_programme <= date_max)
    if filters:
        query = query.where(and_(*filters))
    total = (await db.execute(select(func.count()).select_from(query.order_by(None).subquery()))).scalar_one()
    rows = (await db.execute(
        query.order_by(ProgrammeVoyage.date_depart_programme.desc()).offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()
    items = []
    for v in rows:
        data = _voyage_dict(v)
        # places_disponibles_* en base = capacité ouverte à la vente ; on renvoie
        # aussi ce qui reste, pour que « vendues / total » soit juste.
        sold = v.places_vendues_passagers or 0
        total = v.places_disponibles_passagers or 0
        sold_veh = v.places_vendues_vehicules or 0
        total_veh = v.places_disponibles_vehicules or 0
        data.update({
            "bateau_id": v.bateau_id,
            "route_id": v.route_id,
            "port_depart_id": v.port_depart_id,
            "port_arrivee_id": v.port_arrivee_id,
            "prix_base": v.prix_base,
            "prix_promotionnel": v.prix_promotionnel,
            "places_vendues_passagers": sold,
            "places_totales_passagers": total,
            "places_disponibles_passagers": max(0, total - sold),
            "places_vendues_vehicules": sold_veh,
            "places_totales_vehicules": total_veh,
            "places_disponibles_vehicules": max(0, total_veh - sold_veh),
            "taux_remplissage": round(100 * sold / total, 1) if total else 0,
            "capitaine_nom": v.capitaine_nom,
            "equipage_nombre": v.equipage_nombre,
            "remarques": v.remarques,
            "retard_motif": v.retard_motif,
            "annulation_motif": v.annulation_motif,
        })
        items.append(data)
    return _page(items, total, page, page_size)


@router.get("/stats")
async def stats(user: AdminUser, db: DB, compagnie_id: Optional[int] = None):
    """Chiffres clés du tableau de bord, calculés sur les données réelles."""
    scope = _scope(user, compagnie_id)
    resa_scope = [ProgrammeVoyage.compagnie_id == scope] if scope is not None else []

    by_status_rows = (await db.execute(
        select(Reservation.statut_reservation, func.count(Reservation.id))
        .join(ProgrammeVoyage, Reservation.voyage_id == ProgrammeVoyage.id)
        .where(*resa_scope)
        .group_by(Reservation.statut_reservation)
    )).all()
    by_status = {_enum(s): n for s, n in by_status_rows}

    revenue = (await db.execute(
        select(func.coalesce(func.sum(Paiement.montant), 0))
        .join(Reservation, Paiement.reservation_id == Reservation.id)
        .join(ProgrammeVoyage, Reservation.voyage_id == ProgrammeVoyage.id)
        .where(Paiement.statut == StatutPaiement.reussi, *resa_scope)
    )).scalar_one()

    passengers = (await db.execute(
        select(func.coalesce(func.sum(Reservation.nombre_passagers), 0))
        .join(ProgrammeVoyage, Reservation.voyage_id == ProgrammeVoyage.id)
        .where(Reservation.statut_reservation.in_([StatutReservation.confirme, StatutReservation.termine]), *resa_scope)
    )).scalar_one()

    now = datetime.utcnow()
    upcoming_filters = [ProgrammeVoyage.date_depart_programme >= now]
    if scope is not None:
        upcoming_filters.append(ProgrammeVoyage.compagnie_id == scope)
    upcoming = (await db.execute(
        select(
            func.count(ProgrammeVoyage.id),
            func.coalesce(func.sum(ProgrammeVoyage.places_vendues_passagers), 0),
            func.coalesce(func.sum(ProgrammeVoyage.places_disponibles_passagers), 0),
        ).where(*upcoming_filters)
    )).one()
    sold, capacity = int(upcoming[1] or 0), int(upcoming[2] or 0)

    boats_filter = [Bateau.compagnie_id == scope] if scope is not None else []
    boats = (await db.execute(select(func.count(Bateau.id)).where(*boats_filter))).scalar_one()
    companies = None
    if scope is None:
        companies = (await db.execute(select(func.count(CompagnieBateau.id)))).scalar_one()

    return {
        "reservations_par_statut": by_status,
        "reservations_total": sum(by_status.values()),
        "chiffre_affaires": float(revenue or 0),
        "passagers_confirmes": int(passengers or 0),
        "voyages_a_venir": int(upcoming[0] or 0),
        "taux_remplissage_a_venir": round(100 * sold / capacity, 1) if capacity else 0,
        "bateaux": int(boats or 0),
        "compagnies": companies,
    }
