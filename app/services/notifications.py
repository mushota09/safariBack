"""Notifications : un message dans l'application, et un e-mail si le serveur
a un SMTP configuré et que le compte accepte les e-mails."""
import asyncio
import html
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.notification import Notification, TypeNotification
from app.models.reservation import Reservation, StatutReservation
from app.models.utilisateur import Utilisateur
from app.services.email import email_service

_BG_TASKS: set = set()


def _email_html(titre: str, message: str, lien: Optional[str]) -> str:
    bouton = (
        f'<p style="margin:24px 0"><a href="{html.escape(lien)}" '
        'style="background:#f59e0b;color:#0b1220;padding:12px 20px;border-radius:8px;text-decoration:none;font-weight:600">'
        "Ouvrir Safari</a></p>"
    ) if lien else ""
    return (
        '<div style="font-family:Inter,Arial,sans-serif;max-width:560px;margin:auto;color:#0f172a">'
        f'<h2 style="margin:0 0 12px">{html.escape(titre)}</h2>'
        f'<p style="line-height:1.6">{html.escape(message)}</p>{bouton}'
        '<p style="color:#64748b;font-size:12px">Safari · réservation de traversées</p></div>'
    )


def lien_absolu(chemin: Optional[str]) -> Optional[str]:
    if not chemin:
        return None
    return chemin if chemin.startswith("http") else settings.FRONTEND_URL.rstrip("/") + chemin


def envoyer_email(to: str, titre: str, message: str, lien: Optional[str] = None) -> None:
    """Envoi en tâche de fond : n'attend pas le SMTP et n'échoue jamais la requête."""
    if not settings.smtp_enabled or not to:
        return
    try:
        task = asyncio.get_running_loop().create_task(
            email_service.send_email(to, titre, _email_html(titre, message, lien_absolu(lien)))
        )
    except RuntimeError:
        return
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)


def notifier(
    db: AsyncSession,
    utilisateur: Utilisateur,
    titre: str,
    message: str,
    type: TypeNotification = TypeNotification.info,
    lien: Optional[str] = None,
    email: bool = True,
) -> Notification:
    """Ajoute la notification à la session (le commit de l'appelant l'enregistre)."""
    notif = Notification(utilisateur_id=utilisateur.id, type=type, titre=titre[:200], message=message, lien=lien)
    db.add(notif)
    if email and utilisateur.notification_email:
        envoyer_email(utilisateur.email, titre, message, lien)
    return notif


async def notifier_id(db: AsyncSession, utilisateur_id: int, *args, **kwargs) -> Optional[Notification]:
    user = await db.get(Utilisateur, utilisateur_id)
    return notifier(db, user, *args, **kwargs) if user else None


async def notifier_passagers(
    db: AsyncSession,
    voyage_id: int,
    titre: str,
    message: str,
    type: TypeNotification = TypeNotification.voyage,
    statuts: Iterable[StatutReservation] = (StatutReservation.en_attente, StatutReservation.confirme),
) -> int:
    """Prévient chaque compte ayant une réservation active sur ce départ. Renvoie le nombre de comptes."""
    rows = (await db.execute(
        select(Reservation.id, Utilisateur)
        .join(Utilisateur, Utilisateur.id == Reservation.utilisateur_id)
        .where(Reservation.voyage_id == voyage_id, Reservation.statut_reservation.in_(list(statuts)))
    )).all()
    seen: set[int] = set()
    for reservation_id, user in rows:
        if user.id in seen:
            continue
        seen.add(user.id)
        notifier(db, user, titre, message, type, lien=f"/reservation-details/{reservation_id}")
    return len(seen)
