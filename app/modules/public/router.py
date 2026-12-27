"""Chiffres publics de la page d'accueil (aucune donnée personnelle)."""
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.database import get_db
from app.models.compagnie import Bateau, CompagnieBateau
from app.models.geographie import Port, Ville
from app.models.route import Route
from app.models.voyage import ProgrammeVoyage, StatutVoyage

router = APIRouter(prefix="/public", tags=["Public"])
DB = Annotated[AsyncSession, Depends(get_db)]

_OUVERTS = [StatutVoyage.programme, StatutVoyage.confirme, StatutVoyage.retarde]


@router.get("/apercu")
async def apercu(db: DB):
    """Compagnies, ports, départs de la semaine et lignes les plus desservies."""
    now = datetime.utcnow()
    semaine = now + timedelta(days=7)
    compagnies = (await db.execute(select(func.count(CompagnieBateau.id)))).scalar_one()
    bateaux = (await db.execute(select(func.count(Bateau.id)))).scalar_one()
    ports = (await db.execute(select(func.count(Port.id)))).scalar_one()
    pays = (await db.execute(select(func.count(func.distinct(Ville.pays_id))).select_from(Port).join(Ville, Port.ville_id == Ville.id))).scalar_one()
    departs = (await db.execute(
        select(func.count(ProgrammeVoyage.id)).where(
            ProgrammeVoyage.date_depart_programme.between(now, semaine), ProgrammeVoyage.statut.in_(_OUVERTS)
        )
    )).scalar_one()

    PDep, PArr = aliased(Port), aliased(Port)
    VDep, VArr = aliased(Ville), aliased(Ville)
    rows = (await db.execute(
        select(
            PDep.id, PDep.nom, VDep.nom, PArr.id, PArr.nom, VArr.nom,
            func.count(ProgrammeVoyage.id),
            func.min(func.coalesce(ProgrammeVoyage.prix_promotionnel, ProgrammeVoyage.prix_base)),
            func.min(ProgrammeVoyage.date_depart_programme),
            func.min(Route.duree_estimative),
        )
        .join(PDep, ProgrammeVoyage.port_depart_id == PDep.id)
        .join(PArr, ProgrammeVoyage.port_arrivee_id == PArr.id)
        .join(VDep, PDep.ville_id == VDep.id)
        .join(VArr, PArr.ville_id == VArr.id)
        .outerjoin(Route, ProgrammeVoyage.route_id == Route.id)
        .where(ProgrammeVoyage.date_depart_programme >= now, ProgrammeVoyage.statut.in_(_OUVERTS))
        .group_by(PDep.id, PDep.nom, VDep.nom, PArr.id, PArr.nom, VArr.nom)
        .order_by(func.count(ProgrammeVoyage.id).desc())
        .limit(8)
    )).all()
    lignes = [
        {
            "port_depart_id": a, "port_depart": b, "ville_depart": c,
            "port_arrivee_id": d, "port_arrivee": e, "ville_arrivee": f,
            "departs_a_venir": int(n), "prix_min": float(p) if p is not None else None,
            "prochain_depart": dt, "duree_minutes": int(s) if s is not None else None,
        }
        for a, b, c, d, e, f, n, p, dt, s in rows
    ]
    return {
        "compagnies": int(compagnies), "bateaux": int(bateaux), "ports": int(ports), "pays": int(pays),
        "departs_7_jours": int(departs), "lignes_populaires": lignes,
    }
