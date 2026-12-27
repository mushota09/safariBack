from typing import Annotated, List, Optional
from fastapi import APIRouter, Depends, Query, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.models.utilisateur import Utilisateur
from app.modules.reservation.schemas import (
    ReservationCreate,
    ReservationUpdate,
    ReservationResponse,
    ReservationCancellation,
    BateauStructureResponse,
    ChambresDisponiblesResponse,
    ReservationCreateMultiple
)
from app.modules.reservation.service import reservation_service

router = APIRouter(prefix="/reservations", tags=["Réservations"])


@router.post("", response_model=ReservationResponse)
async def create_reservation(
    reservation_data: ReservationCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[Utilisateur, Depends(get_current_user)]
):
    """Crée une nouvelle réservation"""
    return await reservation_service.create_reservation(db, current_user.id, reservation_data)


@router.get("", response_model=List[ReservationResponse])
async def get_user_reservations(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[Utilisateur, Depends(get_current_user)],
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100)
):
    """Récupère les réservations de l'utilisateur connecté"""
    skip = (page - 1) * page_size
    return await reservation_service.get_user_reservations(
        db,
        current_user.id,
        skip=skip,
        limit=page_size
    )


@router.get("/{reservation_id}", response_model=ReservationResponse)
async def get_reservation(
    reservation_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[Utilisateur, Depends(get_current_user)]
):
    """Récupère une réservation par son ID"""
    return await reservation_service.get_reservation(db, reservation_id, current_user.id)


@router.put("/{reservation_id}", response_model=ReservationResponse)
async def update_reservation(
    reservation_id: int,
    reservation_data: ReservationUpdate,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[Utilisateur, Depends(get_current_user)]
):
    """Met à jour une réservation"""
    return await reservation_service.update_reservation(
        db,
        reservation_id,
        current_user.id,
        reservation_data
    )


@router.post("/{reservation_id}/cancel")
async def cancel_reservation(
    reservation_id: int,
    cancellation_data: ReservationCancellation,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[Utilisateur, Depends(get_current_user)],
    background_tasks: BackgroundTasks
):
    """Annule une réservation"""
    return await reservation_service.cancel_reservation(
        db,
        reservation_id,
        current_user.id,
        cancellation_data.raison,
        background_tasks
    )


@router.get("/voyage/{voyage_id}/structure", response_model=BateauStructureResponse)
async def get_voyage_boat_structure(
    voyage_id: int,
    db: Annotated[AsyncSession, Depends(get_db)]
):
    """Récupère la structure du bateau avec les niveaux, chambres et lits disponibles pour un voyage"""
    return await reservation_service.get_voyage_boat_structure(db, voyage_id)


@router.get("/voyage/{voyage_id}/chambres-disponibles", response_model=ChambresDisponiblesResponse)
async def get_chambres_disponibles(
    voyage_id: int,
    db: Annotated[AsyncSession, Depends(get_db)]
):
    """Récupère toutes les chambres disponibles (structure plate) pour un voyage"""
    return await reservation_service.get_chambres_disponibles(db, voyage_id)


@router.post("/multiple", response_model=ReservationResponse)
async def create_reservation_multiple(
    reservation_data: ReservationCreateMultiple,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[Utilisateur, Depends(get_current_user)]
):
    """Crée une réservation pour plusieurs passagers"""
    return await reservation_service.create_reservation_multiple(db, current_user.id, reservation_data)


@router.post("/{reservation_id}/passagers/{passager_id}/cancel")
async def cancel_passager(
    reservation_id: int,
    passager_id: int,
    cancellation_data: ReservationCancellation,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[Utilisateur, Depends(get_current_user)],
):
    """Annule un passager individuel d'une réservation de groupe."""
    return await reservation_service.cancel_passager(
        db,
        reservation_id,
        passager_id,
        current_user.id,
        cancellation_data.raison,
    )


def _qr_data_url(content: str | None) -> str | None:
    """Image PNG du QR code, encodée pour un affichage direct (data URL)."""
    if not content:
        return None
    import base64
    import io

    import qrcode

    image = qrcode.make(content, box_size=8, border=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


@router.get("/{reservation_id}/billet")
async def get_reservation_ticket(
    reservation_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[Utilisateur, Depends(get_current_user)],
):
    """Billet d'une réservation payée du compte connecté : QR global signé et
    QR individuels (passagers, véhicules) quand ils existent."""
    from fastapi import HTTPException, status
    from sqlalchemy import select

    from app.models.passager import Passager
    from app.models.ticket import Ticket
    from app.models.vehicule import VehiculeReservation

    # Vérifie que la réservation appartient bien au compte (404 sinon).
    reservation = await reservation_service.get_reservation(db, reservation_id, current_user.id)

    ticket = (
        await db.execute(select(Ticket).where(Ticket.reservation_id == reservation.id))
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not available until payment is confirmed",
        )

    passagers = (
        await db.execute(select(Passager).where(Passager.reservation_id == reservation.id))
    ).scalars().all()
    vehicules = (
        await db.execute(
            select(VehiculeReservation).where(VehiculeReservation.reservation_id == reservation.id)
        )
    ).scalars().all()

    return {
        "reservation_id": reservation.id,
        "reference_reservation": reservation.reference_reservation,
        "numero_ticket": ticket.numero_ticket,
        "embarque": ticket.embarque,
        "date_embarquement": ticket.date_embarquement,
        "qr_code": ticket.qr_payload or ticket.qr_code,
        "qr_image": _qr_data_url(ticket.qr_payload or ticket.qr_code),
        "passagers": [
            {
                "id": p.id,
                "nom_complet": p.nom_complet,
                "numero_ticket": p.numero_ticket,
                "statut": getattr(p.statut, "value", p.statut),
                "qr_image": _qr_data_url(p.qr_payload),
            }
            for p in passagers
        ],
        "vehicules": [
            {
                "id": v.id,
                "immatriculation": v.immatriculation,
                "numero_ticket": getattr(v, "numero_ticket", None),
                "qr_image": _qr_data_url(getattr(v, "qr_payload", None)),
            }
            for v in vehicules
        ],
    }


@router.get("/{reservation_id}/billet.pdf")
async def get_reservation_ticket_pdf(
    reservation_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[Utilisateur, Depends(get_current_user)],
):
    """Billet PDF d'une réservation payée du compte connecté."""
    from fastapi import HTTPException, status
    from fastapi.responses import Response

    from app.services.billet_pdf import billet_pdf

    reservation = await reservation_service.get_reservation(db, reservation_id, current_user.id)
    pdf = await billet_pdf(db, reservation)
    if pdf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Le billet sera disponible une fois le paiement confirmé")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="billet-{reservation.reference_reservation}.pdf"', "Cache-Control": "no-store"},
    )
