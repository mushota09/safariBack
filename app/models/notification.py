from datetime import datetime
from typing import TYPE_CHECKING
import enum

from sqlalchemy import Boolean, DateTime, Enum as SQLEnum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.utilisateur import Utilisateur


class TypeNotification(str, enum.Enum):
    billet = "billet"
    paiement = "paiement"
    voyage = "voyage"
    reservation = "reservation"
    compte = "compte"
    info = "info"


class Notification(Base):
    """Message adressé à un compte, affiché dans la cloche et l'écran Notifications."""

    __tablename__ = "notification"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    utilisateur_id: Mapped[int] = mapped_column(Integer, ForeignKey("utilisateur.id", ondelete="CASCADE"), nullable=False, index=True)
    type: Mapped[TypeNotification] = mapped_column(SQLEnum(TypeNotification, name="typenotification"), default=TypeNotification.info, nullable=False)
    titre: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    lien: Mapped[str | None] = mapped_column(String(300), nullable=True)
    lu: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    date_creation: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False, index=True)
