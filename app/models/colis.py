"""Envoi de colis sur les traversées."""
import enum
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Enum as SQLEnum, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import ModeleDeBase


class StatutColis(str, enum.Enum):
    enregistre = "enregistre"
    en_transit = "en_transit"
    arrive = "arrive"
    livre = "livre"
    annule = "annule"


class Colis(ModeleDeBase):
    __tablename__ = "colis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code_suivi: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    compagnie_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("compagnie_bateau.id", ondelete="CASCADE"), nullable=False, index=True
    )
    voyage_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("programme_voyage.id", ondelete="SET NULL"), nullable=True, index=True
    )
    port_depart_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("port.id"), nullable=True)
    port_arrivee_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("port.id"), nullable=True)

    expediteur_nom: Mapped[str] = mapped_column(String(200), nullable=False)
    expediteur_telephone: Mapped[str] = mapped_column(String(30), nullable=False)
    destinataire_nom: Mapped[str] = mapped_column(String(200), nullable=False)
    destinataire_telephone: Mapped[str] = mapped_column(String(30), nullable=False)

    description: Mapped[str] = mapped_column(String(500), nullable=False)
    poids_kg: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    valeur_declaree: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    prix: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)

    statut: Mapped[StatutColis] = mapped_column(SQLEnum(StatutColis), nullable=False, default=StatutColis.enregistre)
    date_livraison: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enregistre_par_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("utilisateur.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
