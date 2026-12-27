"""Billet PDF d'une réservation payée, généré en mémoire.

Une page de synthèse (trajet, horaires, bateau, QR global de la réservation),
puis une carte par passager et par véhicule avec son propre QR quand il existe.
"""
import io
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.compagnie import Bateau, CompagnieBateau
from app.models.geographie import Port
from app.models.passager import Passager
from app.models.reservation import Reservation
from app.models.ticket import Ticket
from app.models.vehicule import VehiculeReservation
from app.models.voyage import ProgrammeVoyage

NAVY = colors.HexColor("#0b1430")
NAVY_2 = colors.HexColor("#142045")
AMBER = colors.HexColor("#f59e0b")
INK = colors.HexColor("#0f172a")
MUTED = colors.HexColor("#64748b")
LINE = colors.HexColor("#e2e8f0")
SOFT = colors.HexColor("#f8fafc")

# Les ports desservis (Burundi, est de la RDC) sont à UTC+2 toute l'année.
HEURE_LOCALE = timezone(timedelta(hours=2))


@dataclass
class Carte:
    titre: str
    sous_titre: str
    numero: Optional[str]
    qr: Optional[str]
    statut: Optional[str] = None


@dataclass
class DonneesBillet:
    reference: str
    numero_ticket: str
    qr: Optional[str]
    port_depart: str
    port_arrivee: str
    depart: datetime
    arrivee: datetime
    bateau: str
    compagnie: str
    compagnie_tel: Optional[str]
    client: str
    montant: float
    nombre_passagers: int
    embarque: bool
    cartes: list[Carte] = field(default_factory=list)


def _local(d: datetime) -> datetime:
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(HEURE_LOCALE)


_JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
_MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]


def _jour(d: datetime) -> str:
    d = _local(d)
    return f"{_JOURS[d.weekday()]} {d.day} {_MOIS[d.month - 1]} {d.year}"


def _heure(d: datetime) -> str:
    return _local(d).strftime("%H:%M")


def _qr_image(content: str) -> ImageReader:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=1)
    qr.add_data(content)
    qr.make(fit=True)
    buf = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
    buf.seek(0)
    return ImageReader(buf)


def _fit(c: canvas.Canvas, text: str, font: str, size: float, max_width: float) -> float:
    """Réduit la taille de police pour qu'un texte tienne dans la largeur donnée."""
    while size > 8 and c.stringWidth(text, font, size) > max_width:
        size -= 0.5
    return size


def rendre_pdf(d: DonneesBillet) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Billet {d.reference}")
    c.setAuthor(d.compagnie)
    c.setSubject(f"{d.port_depart} - {d.port_arrivee}")
    W, H = A4
    M = 18 * mm

    # Bandeau
    c.setFillColor(NAVY)
    c.rect(0, H - 46 * mm, W, 46 * mm, stroke=0, fill=1)
    c.setFillColor(AMBER)
    c.rect(0, H - 47.5 * mm, W, 1.5 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 22)
    c.drawString(M, H - 20 * mm, "SAFARI")
    c.setFont("Helvetica", 10)
    c.setFillColor(colors.HexColor("#cbd5e1"))
    c.drawString(M, H - 27 * mm, "Billet de traversée")
    c.setFont("Helvetica-Bold", 11)
    c.setFillColor(colors.white)
    c.drawRightString(W - M, H - 20 * mm, d.compagnie)
    c.setFont("Helvetica", 9)
    c.setFillColor(colors.HexColor("#cbd5e1"))
    c.drawRightString(W - M, H - 27 * mm, f"Réf. {d.reference}")
    if d.compagnie_tel:
        c.drawRightString(W - M, H - 33 * mm, f"Tél. {d.compagnie_tel}")

    # Trajet
    y = H - 70 * mm
    col = (W - 2 * M) / 2
    for i, (label, port, quand) in enumerate([("DÉPART", d.port_depart, d.depart), ("ARRIVÉE", d.port_arrivee, d.arrivee)]):
        x = M + i * col
        c.setFont("Helvetica-Bold", 8)
        c.setFillColor(MUTED)
        c.drawString(x, y + 12 * mm, label)
        size = _fit(c, port, "Helvetica-Bold", 20, col - 8 * mm)
        c.setFont("Helvetica-Bold", size)
        c.setFillColor(INK)
        c.drawString(x, y + 4 * mm, port)
        c.setFont("Helvetica-Bold", 26)
        c.setFillColor(NAVY)
        c.drawString(x, y - 7 * mm, _heure(quand))
        c.setFont("Helvetica", 10)
        c.setFillColor(MUTED)
        c.drawString(x, y - 13 * mm, _jour(quand))
    c.setStrokeColor(AMBER)
    c.setLineWidth(1.2)
    mid = M + col - 6 * mm
    c.line(mid - 6 * mm, y - 1 * mm, mid + 2 * mm, y - 1 * mm)
    c.line(mid + 2 * mm, y - 1 * mm, mid - 0.5 * mm, y + 1.5 * mm)
    c.line(mid + 2 * mm, y - 1 * mm, mid - 0.5 * mm, y - 3.5 * mm)

    # Détails + QR global
    top = y - 24 * mm
    box_h = 62 * mm
    c.setFillColor(SOFT)
    c.setStrokeColor(LINE)
    c.setLineWidth(0.8)
    c.roundRect(M, top - box_h, W - 2 * M, box_h, 4 * mm, stroke=1, fill=1)
    rows = [
        ("Passager principal", d.client),
        ("Bateau", d.bateau),
        ("N° de billet", d.numero_ticket),
        ("Passagers", str(d.nombre_passagers)),
        ("Montant payé", f"{d.montant:,.2f} USD".replace(",", " ")),
        ("Statut", "Embarqué" if d.embarque else "Valide, non embarqué"),
    ]
    ry = top - 10 * mm
    for label, value in rows:
        c.setFont("Helvetica", 8.5)
        c.setFillColor(MUTED)
        c.drawString(M + 6 * mm, ry, label)
        c.setFont("Helvetica-Bold", 10.5)
        c.setFillColor(INK)
        c.drawString(M + 42 * mm, ry, value[:60])
        ry -= 8.5 * mm
    if d.qr:
        qs = 48 * mm
        qx = W - M - qs - 7 * mm
        qy = top - box_h + 9 * mm
        c.drawImage(_qr_image(d.qr), qx, qy, qs, qs)
        c.setFont("Helvetica", 7.5)
        c.setFillColor(MUTED)
        c.drawCentredString(qx + qs / 2, qy - 4.5 * mm, "QR de la réservation")

    # Consignes
    cy = top - box_h - 12 * mm
    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(INK)
    c.drawString(M, cy, "À savoir avant d'embarquer")
    c.setFont("Helvetica", 9)
    c.setFillColor(MUTED)
    for i, line in enumerate([
        "Présentez-vous au port au moins 30 minutes avant le départ.",
        "Munissez-vous d'une pièce d'identité valide, au nom du passager.",
        "Montrez ce billet, imprimé ou sur téléphone : l'agent scanne le QR code.",
        f"Heures indiquées en heure locale (UTC+2). Billet émis le {_jour(datetime.now(timezone.utc))}.",
    ]):
        c.drawString(M + 4 * mm, cy - (6 + i * 5.5) * mm, f"•  {line}")

    # Cartes individuelles
    if d.cartes:
        ty = cy - 34 * mm
        card_h = 38 * mm
        for carte in d.cartes:
            if ty - card_h < 20 * mm:
                _pied(c, d, W, M)
                c.showPage()
                ty = H - M - 6 * mm
            c.setFillColor(colors.white)
            c.setStrokeColor(LINE)
            c.roundRect(M, ty - card_h, W - 2 * M, card_h, 3 * mm, stroke=1, fill=1)
            c.setFillColor(AMBER)
            c.rect(M, ty - card_h, 2 * mm, card_h, stroke=0, fill=1)
            c.setFont("Helvetica", 8)
            c.setFillColor(MUTED)
            c.drawString(M + 7 * mm, ty - 8 * mm, carte.sous_titre.upper())
            c.setFont("Helvetica-Bold", _fit(c, carte.titre, "Helvetica-Bold", 13, W - 2 * M - 50 * mm))
            c.setFillColor(INK)
            c.drawString(M + 7 * mm, ty - 15 * mm, carte.titre)
            c.setFont("Helvetica", 9)
            c.setFillColor(MUTED)
            if carte.numero:
                c.drawString(M + 7 * mm, ty - 22 * mm, f"Billet {carte.numero}")
            if carte.statut:
                c.drawString(M + 7 * mm, ty - 28 * mm, carte.statut)
            c.drawString(M + 7 * mm, ty - 34 * mm, f"{d.port_depart} – {d.port_arrivee} · {_heure(d.depart)}, {_jour(d.depart)}")
            if carte.qr:
                qs = 30 * mm
                c.drawImage(_qr_image(carte.qr), W - M - qs - 4 * mm, ty - card_h + 4 * mm, qs, qs)
            ty -= card_h + 5 * mm

    _pied(c, d, W, M)
    c.showPage()
    c.save()
    return buf.getvalue()


def _pied(c: canvas.Canvas, d: DonneesBillet, W: float, M: float) -> None:
    c.setStrokeColor(LINE)
    c.line(M, 14 * mm, W - M, 14 * mm)
    c.setFont("Helvetica", 7.5)
    c.setFillColor(MUTED)
    c.drawString(M, 9 * mm, f"{d.compagnie} · Réf. {d.reference} · Billet {d.numero_ticket}")
    c.drawRightString(W - M, 9 * mm, f"Page {c.getPageNumber()}")


_STATUTS_PASSAGER = {"en_attente": "En attente", "confirme": "Valide", "embarque": "Embarqué", "annule": "Annulé"}


async def donnees_billet(db: AsyncSession, reservation: Reservation, ticket: Ticket) -> DonneesBillet:
    voyage = await db.get(ProgrammeVoyage, reservation.voyage_id)
    dep = await db.get(Port, voyage.port_depart_id)
    arr = await db.get(Port, voyage.port_arrivee_id)
    bateau = await db.get(Bateau, voyage.bateau_id)
    compagnie = await db.get(CompagnieBateau, voyage.compagnie_id)
    from app.models.utilisateur import Utilisateur
    client = await db.get(Utilisateur, reservation.utilisateur_id)

    passagers = (await db.execute(select(Passager).where(Passager.reservation_id == reservation.id).order_by(Passager.id))).scalars().all()
    vehicules = (await db.execute(select(VehiculeReservation).where(VehiculeReservation.reservation_id == reservation.id).order_by(VehiculeReservation.id))).scalars().all()

    cartes = [
        Carte(
            titre=p.nom_complet,
            sous_titre="Passager",
            numero=p.numero_ticket,
            qr=p.qr_payload,
            statut="Embarqué" if p.embarque else _STATUTS_PASSAGER.get(getattr(p.statut, "value", str(p.statut)), None),
        )
        for p in passagers
    ]
    for v in vehicules:
        nom = " ".join(x for x in [getattr(v, "marque", None), getattr(v, "modele", None)] if x) or "Véhicule"
        cartes.append(Carte(
            titre=f"{nom} · {v.immatriculation}",
            sous_titre=f"Véhicule ({getattr(getattr(v, 'type_vehicule', None), 'value', getattr(v, 'type_vehicule', '')) or 'véhicule'})",
            numero=v.numero_ticket,
            qr=None if v.annule else v.qr_payload,
            statut="Annulé" if v.annule else ("Embarqué" if v.embarque else "Valide"),
        ))

    return DonneesBillet(
        reference=reservation.reference_reservation,
        numero_ticket=ticket.numero_ticket,
        qr=ticket.qr_payload or ticket.qr_code,
        port_depart=dep.nom if dep else "?",
        port_arrivee=arr.nom if arr else "?",
        depart=voyage.date_depart_programme,
        arrivee=voyage.date_arrivee_programmee,
        bateau=bateau.nom if bateau else "—",
        compagnie=compagnie.nom if compagnie else "Safari",
        compagnie_tel=getattr(compagnie, "telephone", None) if compagnie else None,
        client=(client.nom_complet or client.username) if client else "—",
        montant=float(reservation.montant_total or 0),
        nombre_passagers=reservation.nombre_passagers or len(passagers) or 1,
        embarque=bool(ticket.embarque),
        cartes=cartes,
    )


async def billet_pdf(db: AsyncSession, reservation: Reservation) -> Optional[bytes]:
    """PDF du billet, ou None tant que la réservation n'a pas de billet (non payée)."""
    ticket = (await db.execute(select(Ticket).where(Ticket.reservation_id == reservation.id))).scalar_one_or_none()
    if ticket is None:
        return None
    return rendre_pdf(await donnees_billet(db, reservation, ticket))
