"""Prix d'un départ : tarif saisonnier de la route et codes promo.

Règles :
- un prix promotionnel fixé sur le départ prime sur tout le reste ;
- sinon le prix de base est multiplié par le coefficient de la saison qui
  couvre la date de départ (tarif saisonnier de la route), s'il y en a un ;
- un code promo s'applique ensuite sur le montant de la réservation.
"""
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.promotion import Promotion, TypeReduction
from app.models.route import TarifSaisonnier
from app.models.voyage import ProgrammeVoyage


def _depart_date(voyage: ProgrammeVoyage) -> date:
    d = voyage.date_depart_programme
    return d.date() if isinstance(d, datetime) else d


def saison_applicable(voyage: ProgrammeVoyage, tarifs: Iterable[TarifSaisonnier]) -> Optional[TarifSaisonnier]:
    jour = _depart_date(voyage)
    matches = [t for t in tarifs if t.date_debut <= jour <= t.date_fin]
    # La saison la plus courte (la plus précise) l'emporte en cas de chevauchement.
    return min(matches, key=lambda t: ((t.date_fin - t.date_debut).days, -t.id)) if matches else None


def prix_unitaire_depuis(voyage: ProgrammeVoyage, tarifs: Iterable[TarifSaisonnier]) -> float:
    if voyage.prix_promotionnel:
        return round(float(voyage.prix_promotionnel), 2)
    saison = saison_applicable(voyage, tarifs)
    coef = saison.coefficient if saison else 1.0
    return round(float(voyage.prix_base) * coef, 2)


async def prix_unitaire(db: AsyncSession, voyage: ProgrammeVoyage) -> float:
    """Prix d'une place passager pour ce départ."""
    if voyage.prix_promotionnel or not voyage.route_id:
        return prix_unitaire_depuis(voyage, [])
    tarifs = (await db.execute(select(TarifSaisonnier).where(TarifSaisonnier.route_id == voyage.route_id))).scalars().all()
    return prix_unitaire_depuis(voyage, tarifs)


@dataclass
class Remise:
    promotion: Promotion
    montant_remise: float
    montant_final: float


def normaliser_code(code: str) -> str:
    return code.strip().upper()


async def trouver_promotion(db: AsyncSession, code: str, voyage: ProgrammeVoyage) -> Promotion:
    """Promotion valable pour ce départ, ou erreur 422 avec la raison."""
    promo = (await db.execute(select(Promotion).where(Promotion.code_promo == normaliser_code(code)))).scalar_one_or_none()
    if promo is None or promo.compagnie_id != voyage.compagnie_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Code promo inconnu pour ce voyage")
    if not promo.actif:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Ce code promo n'est plus actif")
    today = date.today()
    if today < promo.date_debut:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Ce code promo n'est pas encore valable")
    if today > promo.date_fin:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Ce code promo a expiré")
    if promo.nombre_utilisations_max is not None and promo.nombre_utilisations >= promo.nombre_utilisations_max:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Ce code promo a atteint son nombre d'utilisations")
    return promo


def calculer_remise(promo: Promotion, montant: float) -> Remise:
    if promo.type_reduction == TypeReduction.pourcentage:
        remise = montant * min(promo.valeur_reduction, 100) / 100
    else:
        remise = promo.valeur_reduction
    remise = round(min(max(remise, 0), montant), 2)
    return Remise(promotion=promo, montant_remise=remise, montant_final=round(montant - remise, 2))


async def appliquer_code(db: AsyncSession, code: Optional[str], voyage: ProgrammeVoyage, montant: float) -> tuple[float, Optional[Remise]]:
    """Applique un code promo (et compte son utilisation) ; sans code, montant inchangé."""
    if not code or not code.strip():
        return montant, None
    promo = await trouver_promotion(db, code, voyage)
    remise = calculer_remise(promo, montant)
    promo.nombre_utilisations = (promo.nombre_utilisations or 0) + 1
    return remise.montant_final, remise
