"""Membres d'équipage des bateaux d'une compagnie."""
import enum
from datetime import date

from sqlalchemy import Date, Enum as SQLEnum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import ModeleDeBase


class PosteEquipage(str, enum.Enum):
    capitaine = "capitaine"
    second = "second"
    mecanicien = "mecanicien"
    matelot = "matelot"
    steward = "steward"
    securite = "securite"
    autre = "autre"


class StatutEquipage(str, enum.Enum):
    actif = "actif"
    conge = "conge"
    inactif = "inactif"


class MembreEquipage(ModeleDeBase):
    __tablename__ = "membre_equipage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    compagnie_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("compagnie_bateau.id", ondelete="CASCADE"), nullable=False, index=True
    )
    bateau_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("bateau.id", ondelete="SET NULL"), nullable=True, index=True
    )
    nom_complet: Mapped[str] = mapped_column(String(200), nullable=False)
    poste: Mapped[PosteEquipage] = mapped_column(SQLEnum(PosteEquipage), nullable=False, default=PosteEquipage.matelot)
    telephone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    numero_licence: Mapped[str | None] = mapped_column(String(80), nullable=True)
    date_expiration_licence: Mapped[date | None] = mapped_column(Date, nullable=True)
    statut: Mapped[StatutEquipage] = mapped_column(SQLEnum(StatutEquipage), nullable=False, default=StatutEquipage.actif)
    photo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
