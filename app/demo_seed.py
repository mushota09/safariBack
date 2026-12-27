"""Données de démonstration réalistes (région des Grands Lacs).

Lancement :
  - au démarrage de l'API quand la variable SEED_DEMO vaut true ;
  - ou à la main : ``python -m scripts.seed_demo``.

Règles :
  - idempotent : chaque donnée de référence est retrouvée par sa clé unique
    avant d'être créée, et l'activité (départs, réservations, colis…) n'est
    créée qu'une fois, tant qu'aucun départ de démonstration n'existe ;
  - rien n'est supprimé ni modifié en dehors des données de démonstration ;
  - toutes les données sont repérables : licences ``DEMO-…``, comptes en
    ``@demo.safari.app``, codes promo ``DEMO…``, réservations ``DEMO-…``,
    colis ``COL-DEMO…``, remarque « [démo] » sur les départs ;
  - aucun mot de passe n'est écrit dans le code : les comptes de démonstration
    prennent DEMO_ACCOUNTS_PASSWORD s'il est défini, sinon un mot de passe
    aléatoire inutilisable (un administrateur peut générer un lien de
    réinitialisation depuis l'écran Agents).
"""
from __future__ import annotations

import os
import random
import secrets
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Bateau,
    Chambre,
    Colis,
    CompagnieBateau,
    ImageBateau,
    Journal,
    Lit,
    MembreEquipage,
    Niveau,
    Notification,
    Paiement,
    Pays,
    Port,
    ProgrammeVoyage,
    Promotion,
    Reservation,
    ReservationPassager,
    Route,
    TarifSaisonnier,
    Ticket,
    TypeBateau,
    Ville,
)
from app.models.colis import StatutColis
from app.models.compagnie import TypeLit
from app.models.equipage import PosteEquipage, StatutEquipage
from app.models.journal import NiveauLog
from app.models.notification import TypeNotification
from app.models.paiement import ModePaiement, StatutPaiement
from app.models.promotion import TypeReduction
from app.models.reservation import ReservationMode, StatutReservation, TypeReservation
from app.models.route import TypeSaison
from app.models.utilisateur import RoleUtilisateur, Utilisateur
from app.models.voyage import StatutVoyage
from app.modules.auth.service import auth_service
from app.services.ticket_signing import build_global_ticket

DEMO_DOMAIN = "demo.safari.app"
DEMO_TAG = "[démo]"
UTC = timezone.utc
# Heure de Bujumbura / Goma / Kigoma côté affichage : UTC+2 (Kigoma UTC+3, ignoré ici).
LOCAL_OFFSET = timedelta(hours=2)

# --------------------------------------------------------------------------- #
# Référentiel
# --------------------------------------------------------------------------- #
PAYS = [
    ("République démocratique du Congo", "CD"),
    ("Burundi", "BI"),
    ("Tanzanie", "TZ"),
    ("Zambie", "ZM"),
    ("Rwanda", "RW"),
]

# (code port, nom du port, ville, code pays, lat, lon, ouverture, fermeture, capacité quai, installations)
PORTS = [
    ("CDKLM", "Port de Kalemie", "Kalemie", "CD", -5.9361, 29.1979, "06:00", "19:00", 6, "Salle d'attente, guichets, parking"),
    ("CDUVI", "Port d'Uvira (Kalundu)", "Uvira", "CD", -3.3925, 29.1402, "05:30", "19:30", 5, "Salle d'attente, guichets, quai à véhicules"),
    ("CDMOB", "Port de Moba", "Moba", "CD", -7.0372, 29.7708, "06:00", "18:00", 3, "Guichet, abri"),
    ("CDBAR", "Port de Baraka", "Baraka", "CD", -4.1031, 29.0939, "06:00", "18:00", 3, "Guichet, abri"),
    ("BIBJM", "Port de Bujumbura", "Bujumbura", "BI", -3.3863, 29.3529, "05:30", "20:00", 8, "Terminal passagers, douane, restauration, parking"),
    ("BIRUM", "Port de Rumonge", "Rumonge", "BI", -3.9735, 29.4316, "06:00", "18:30", 3, "Guichet, abri"),
    ("TZKGM", "Port de Kigoma", "Kigoma", "TZ", -4.8784, 29.6253, "06:00", "20:00", 7, "Terminal passagers, douane, quai à véhicules"),
    ("ZMMPU", "Port de Mpulungu", "Mpulungu", "ZM", -8.7623, 31.1118, "06:00", "19:00", 5, "Terminal passagers, douane"),
    ("CDGOM", "Port de Goma", "Goma", "CD", -1.6857, 29.2253, "05:30", "19:30", 6, "Terminal passagers, guichets, quai à véhicules"),
    ("CDBKV", "Port de Bukavu", "Bukavu", "CD", -2.4925, 28.8571, "05:30", "19:30", 6, "Terminal passagers, guichets"),
    ("RWRUB", "Port de Rubavu", "Rubavu", "RW", -1.7027, 29.2580, "06:00", "19:00", 4, "Terminal passagers, douane"),
    ("RWKAR", "Port de Karongi", "Karongi", "RW", -2.0603, 29.3456, "06:00", "18:30", 3, "Guichet, abri"),
]

COMPAGNIES = [
    {
        "licence": "DEMO-TGX-001",
        "nom": "Tanganyika Express",
        "code_admin": "DEMO-TGX",
        "telephone": "+257 22 21 40 10",
        "siege": "Boulevard du Port, Bujumbura, Burundi",
        "site": "https://tanganyika-express.demo.safari.app",
        "pays": "Burundi",
        "creation": date(2011, 3, 14),
        "commission": 0.08,
        "politique": "Annulation gratuite jusqu'à 48 h avant le départ, 25 % retenus ensuite, aucun remboursement après le départ.",
    },
    {
        "licence": "DEMO-KVN-002",
        "nom": "Kivu Navigation",
        "code_admin": "DEMO-KVN",
        "telephone": "+243 99 712 45 80",
        "siege": "Avenue du Lac, Goma, RD Congo",
        "site": "https://kivu-navigation.demo.safari.app",
        "pays": "République démocratique du Congo",
        "creation": date(2015, 9, 2),
        "commission": 0.07,
        "politique": "Annulation gratuite jusqu'à 24 h avant le départ, 30 % retenus ensuite.",
    },
    {
        "licence": "DEMO-GLF-003",
        "nom": "Grands Lacs Ferries",
        "code_admin": "DEMO-GLF",
        "telephone": "+255 28 280 31 55",
        "siege": "Lake Tanganyika Road, Kigoma, Tanzanie",
        "site": "https://grands-lacs-ferries.demo.safari.app",
        "pays": "Tanzanie",
        "creation": date(2008, 6, 21),
        "commission": 0.09,
        "politique": "Annulation gratuite jusqu'à 72 h avant le départ, 20 % retenus ensuite.",
    },
    {
        "licence": "DEMO-AML-004",
        "nom": "Amani Lake Lines",
        "code_admin": "DEMO-AML",
        "telephone": "+243 81 455 20 19",
        "siege": "Quartier Kituku, Kalemie, RD Congo",
        "site": "https://amani-lake-lines.demo.safari.app",
        "pays": "République démocratique du Congo",
        "creation": date(2018, 1, 8),
        "commission": 0.06,
        "politique": "Annulation gratuite jusqu'à 24 h avant le départ, 50 % retenus ensuite.",
    },
]

# (licence compagnie, nom, immatriculation, type, passagers, véhicules, vitesse, longueur, clim, wifi, resto, boutique, cabines)
BATEAUX = [
    ("DEMO-TGX-001", "MV Tanganyika Star", "DEMO-BI-0141", "Ferry rapide", 180, 0, 24.0, 38.5, True, True, True, False, False),
    ("DEMO-TGX-001", "MV Rumonge Pride", "DEMO-BI-0142", "Ferry mixte", 320, 12, 16.0, 62.0, True, False, True, True, True),
    ("DEMO-KVN-002", "MV Kivu Express", "DEMO-CD-2201", "Vedette", 90, 0, 28.0, 24.0, True, True, False, False, False),
    ("DEMO-KVN-002", "MV Idjwi Breeze", "DEMO-CD-2202", "Ferry mixte", 240, 8, 15.0, 48.0, False, False, True, True, False),
    ("DEMO-GLF-003", "MV Kigoma Queen", "DEMO-TZ-3301", "Ferry de croisière", 420, 20, 14.0, 71.0, True, True, True, True, True),
    ("DEMO-GLF-003", "MV Mpulungu Spirit", "DEMO-TZ-3302", "Ferry mixte", 260, 10, 15.5, 55.0, True, False, True, False, True),
    ("DEMO-AML-004", "MV Amani", "DEMO-CD-4401", "Ferry rapide", 150, 0, 22.0, 34.0, True, True, False, False, False),
    ("DEMO-AML-004", "MV Neema", "DEMO-CD-4402", "Ferry mixte", 200, 6, 13.5, 44.0, False, False, True, False, False),
]

# Routes : (licence, départ, arrivée, prix USD, milles nautiques, durée minutes)
ROUTES = [
    ("DEMO-TGX-001", "BIBJM", "CDUVI", 15, 13, 75),
    ("DEMO-TGX-001", "CDUVI", "BIBJM", 15, 13, 75),
    ("DEMO-TGX-001", "BIBJM", "BIRUM", 22, 40, 150),
    ("DEMO-TGX-001", "BIRUM", "BIBJM", 22, 40, 150),
    ("DEMO-TGX-001", "BIBJM", "TZKGM", 45, 95, 330),
    ("DEMO-TGX-001", "TZKGM", "BIBJM", 45, 95, 330),
    ("DEMO-KVN-002", "CDGOM", "CDBKV", 35, 58, 180),
    ("DEMO-KVN-002", "CDBKV", "CDGOM", 35, 58, 180),
    ("DEMO-KVN-002", "CDGOM", "RWKAR", 28, 30, 120),
    ("DEMO-KVN-002", "RWRUB", "CDBKV", 32, 55, 170),
    ("DEMO-GLF-003", "TZKGM", "ZMMPU", 85, 300, 1320),
    ("DEMO-GLF-003", "ZMMPU", "TZKGM", 85, 300, 1320),
    ("DEMO-GLF-003", "TZKGM", "CDKLM", 55, 80, 360),
    ("DEMO-GLF-003", "CDKLM", "TZKGM", 55, 80, 360),
    ("DEMO-AML-004", "CDKLM", "CDUVI", 60, 175, 600),
    ("DEMO-AML-004", "CDUVI", "CDKLM", 60, 175, 600),
    ("DEMO-AML-004", "CDKLM", "CDMOB", 38, 70, 300),
    ("DEMO-AML-004", "CDMOB", "CDKLM", 38, 70, 300),
    ("DEMO-AML-004", "CDUVI", "CDBAR", 18, 45, 180),
]

# Heures locales de départ par compagnie.
HORAIRES = {
    "DEMO-TGX-001": [time(7, 0), time(14, 30)],
    "DEMO-KVN-002": [time(7, 30), time(13, 0)],
    "DEMO-GLF-003": [time(8, 0)],
    "DEMO-AML-004": [time(6, 30)],
}

PRENOMS = [
    "Aline", "Jean-Claude", "Divine", "Patrick", "Grâce", "Emmanuel", "Esther", "Olivier", "Clarisse",
    "Christian", "Nadège", "Fiston", "Sandrine", "Didier", "Josiane", "Eric", "Ange", "Moïse",
    "Joséphine", "Pacifique", "Héritier", "Chantal", "Amani", "Neema", "Baraka", "Rehema", "Juma",
    "Fatuma", "Innocent", "Gloria", "Kevin", "Solange", "Alain", "Bénédicte", "Gaston",
]
NOMS = [
    "Ndayishimiye", "Mukendi", "Nshimirimana", "Kabila", "Hakizimana", "Mwamba", "Niyonzima", "Kasongo",
    "Bizimana", "Ilunga", "Nkurunziza", "Mutombo", "Irakoze", "Lukusa", "Uwimana", "Mbuyi", "Habimana",
    "Kalala", "Ntakirutimana", "Banza", "Mushimiyimana", "Mapendo", "Juma", "Mrisho", "Mwakasege",
]

DESCRIPTIONS_COLIS = [
    "Cartons de savon (12 cartons)", "Sacs de riz 25 kg (4 sacs)", "Pièces détachées de moto",
    "Médicaments sous scellé", "Tissus pagne (2 balles)", "Panneau solaire 200 W", "Documents administratifs",
    "Poisson séché (sacs)", "Ordinateur portable", "Huile de palme (bidons)", "Matériel scolaire",
    "Téléphones (carton scellé)", "Ciment (5 sacs)", "Café vert (sacs de 60 kg)",
]

TITRES_NOTIF = {
    TypeNotification.reservation: ("Réservation enregistrée", "Votre réservation {ref} est enregistrée. Réglez-la avant l'expiration pour garder vos places."),
    TypeNotification.paiement: ("Paiement reçu", "Nous avons bien reçu votre paiement pour la réservation {ref}."),
    TypeNotification.billet: ("Votre billet est prêt", "Le billet de la réservation {ref} est disponible. Présentez son QR code à l'embarquement."),
    TypeNotification.voyage: ("Changement d'horaire", "Le départ de votre traversée {ref} est retardé de 45 minutes."),
}


def _demo_password_hash() -> str:
    password = os.getenv("DEMO_ACCOUNTS_PASSWORD", "").strip()
    if len(password) >= 12:
        return auth_service.get_password_hash(password)
    return auth_service.get_password_hash(secrets.token_urlsafe(32))


def _local(d: date, t: time) -> datetime:
    """Date et heure locales (UTC+2) converties en UTC."""
    return datetime.combine(d, t, tzinfo=UTC) - LOCAL_OFFSET


# --------------------------------------------------------------------------- #
# Création idempotente du référentiel
# --------------------------------------------------------------------------- #
async def _get_or_create(db: AsyncSession, model, where: dict, values: dict):
    stmt = select(model)
    for key, value in where.items():
        stmt = stmt.where(getattr(model, key) == value)
    obj = (await db.execute(stmt)).scalars().first()
    if obj is None:
        obj = model(**where, **values)
        db.add(obj)
        await db.flush()
    return obj


async def _referentiel(db: AsyncSession) -> dict:
    pays = {}
    for nom, code in PAYS:
        existing = (await db.execute(select(Pays).where((Pays.code == code) | (Pays.nom == nom)))).scalars().first()
        if existing is None:
            existing = Pays(nom=nom, code=code)
            db.add(existing)
            await db.flush()
        pays[code] = existing

    ports = {}
    for code, nom, ville_nom, pays_code, lat, lon, ouv, ferm, quai, inst in PORTS:
        ville = await _get_or_create(
            db, Ville, {"nom": ville_nom, "pays_id": pays[pays_code].id}, {"latitude": lat, "longitude": lon}
        )
        ports[code] = await _get_or_create(
            db,
            Port,
            {"code_international": code},
            {
                "ville_id": ville.id,
                "nom": nom,
                "latitude": lat,
                "longitude": lon,
                "adresse": f"{nom}, {ville_nom}",
                "horaires_ouverture": ouv,
                "horaires_fermeture": ferm,
                "capacite_quai": quai,
                "installations": inst,
            },
        )

    compagnies = {}
    for c in COMPAGNIES:
        compagnies[c["licence"]] = await _get_or_create(
            db,
            CompagnieBateau,
            {"numero_licence": c["licence"]},
            {
                "nom": c["nom"],
                "code_admin": c["code_admin"],
                "telephone": c["telephone"],
                "email": f"contact.{c['code_admin'].split('-')[1].lower()}@{DEMO_DOMAIN}",
                "adresse_siege": c["siege"],
                "site_web": c["site"],
                "numero_registre": c["licence"].replace("DEMO", "RCCM"),
                "pays_immatriculation": c["pays"],
                "date_creation_compagnie": c["creation"],
                "taux_commission": c["commission"],
                "politique_annulation": c["politique"],
            },
        )

    bateaux = {}
    today = date.today()
    for lic, nom, imm, type_nom, pax, veh, vitesse, longueur, clim, wifi, resto, boutique, cabines in BATEAUX:
        comp = compagnies[lic]
        type_bateau = await _get_or_create(
            db, TypeBateau, {"compagnie_id": comp.id, "nom": type_nom}, {"capacite": pax, "description": type_nom}
        )
        bateau = await _get_or_create(
            db,
            Bateau,
            {"immatriculation": imm},
            {
                "compagnie_id": comp.id,
                "type_bateau_id": type_bateau.id,
                "nom": nom,
                "capacite": pax,
                "capacite_passagers": pax,
                "capacite_vehicules": veh or None,
                "vitesse_croisiere": vitesse,
                "longueur": longueur,
                "tirant_eau": round(longueur / 18, 1),
                "puissance_moteur": round(longueur * 32),
                "clim": clim,
                "wifi": wifi,
                "restaurant": resto,
                "boutique": boutique,
                "cabines": cabines,
                "en_maintenance": False,
                "date_derniere_revision": today - timedelta(days=60 + len(nom) * 3),
                "date_prochaine_revision": today + timedelta(days=120 + len(nom) * 5),
            },
        )
        bateaux[imm] = bateau
        if cabines and not (await db.scalar(select(func.count(Niveau.id)).where(Niveau.bateau_id == bateau.id))):
            await _structure(db, bateau)

    routes = {}
    for lic, dep, arr, prix, milles, duree in ROUTES:
        comp = compagnies[lic]
        routes[(lic, dep, arr)] = await _get_or_create(
            db,
            Route,
            {"compagnie_id": comp.id, "port_depart_id": ports[dep].id, "port_arrivee_id": ports[arr].id},
            {"prix_base": float(prix), "distance_milles": float(milles), "duree_estimative": duree},
        )

    return {"pays": pays, "ports": ports, "compagnies": compagnies, "bateaux": bateaux, "routes": routes}


async def _structure(db: AsyncSession, bateau: Bateau) -> None:
    """Pont principal (sièges) + pont cabines avec lits, pour les bateaux à cabines."""
    pont = Niveau(bateau_id=bateau.id, numero_niveau=1, nom="Pont principal", multiplicateur_prix=1.0,
                  description="Sièges numérotés, salle climatisée")
    cabines = Niveau(bateau_id=bateau.id, numero_niveau=2, nom="Pont cabines", multiplicateur_prix=1.6,
                     description="Cabines privées avec lits")
    db.add_all([pont, cabines])
    await db.flush()
    for i in range(1, 9):
        double = i % 3 == 0
        chambre = Chambre(
            niveau_id=cabines.id,
            numero_chambre=f"C{200 + i}",
            prix_base=25.0 if double else 15.0,
            type_chambre="Cabine double" if double else "Cabine 2 couchettes",
            fenetre=i % 2 == 0,
            salle_de_bain=double,
        )
        db.add(chambre)
        await db.flush()
        if double:
            db.add(Lit(chambre_id=chambre.id, numero_lit="1", type_lit=TypeLit.double, prix_supplementaire=10.0, taille="140 cm"))
        else:
            db.add_all([
                Lit(chambre_id=chambre.id, numero_lit="1", type_lit=TypeLit.superpose, prix_supplementaire=0.0, taille="90 cm"),
                Lit(chambre_id=chambre.id, numero_lit="2", type_lit=TypeLit.superpose, prix_supplementaire=0.0, taille="90 cm"),
            ])
    await db.flush()


async def _comptes(db: AsyncSession, compagnies: dict, rng: random.Random) -> dict:
    password_hash = _demo_password_hash()
    reset_passwords = len(os.getenv("DEMO_ACCOUNTS_PASSWORD", "").strip()) >= 12

    async def compte(email: str, username: str, nom: str, role: RoleUtilisateur, compagnie_id=None, tel=None):
        user = (await db.execute(select(Utilisateur).where(Utilisateur.email == email))).scalars().first()
        if user is None:
            user = Utilisateur(
                username=username[:50],
                email=email,
                hashed_password=password_hash,
                nom_complet=nom,
                role=role,
                compagnie_id=compagnie_id,
                numero_telephone=tel,
                is_active=True,
                is_superuser=False,
                langue_preferee="fr",
            )
            db.add(user)
            await db.flush()
        elif reset_passwords:
            user.hashed_password = password_hash
        return user

    admins, agents, clients = {}, {}, []
    for c in COMPAGNIES:
        comp = compagnies[c["licence"]]
        slug = c["code_admin"].split("-")[1].lower()
        admins[c["licence"]] = await compte(
            f"admin.{slug}@{DEMO_DOMAIN}", f"demo_admin_{slug}", f"{rng.choice(PRENOMS)} {rng.choice(NOMS)}",
            RoleUtilisateur.admin_compagnie, comp.id,
        )
        agents[c["licence"]] = [
            await compte(
                f"agent{i}.{slug}@{DEMO_DOMAIN}", f"demo_agent{i}_{slug}", f"{rng.choice(PRENOMS)} {rng.choice(NOMS)}",
                RoleUtilisateur.agent, comp.id,
            )
            for i in (1, 2)
        ]

    used = set()
    for i in range(1, 31):
        while True:
            prenom, nom = rng.choice(PRENOMS), rng.choice(NOMS)
            if (prenom, nom) not in used:
                used.add((prenom, nom))
                break
        slug = f"{prenom}.{nom}".lower().replace("é", "e").replace("è", "e").replace("â", "a").replace("ï", "i").replace("-", "")
        clients.append(
            await compte(
                f"{slug}@{DEMO_DOMAIN}", f"demo_{slug}", f"{prenom} {nom}", RoleUtilisateur.client,
                tel=f"+2579{i:07d}"[:13],
            )
        )
    return {"admins": admins, "agents": agents, "clients": clients}


# --------------------------------------------------------------------------- #
# Activité (créée une seule fois)
# --------------------------------------------------------------------------- #
async def _deja_seedee(db: AsyncSession) -> bool:
    return bool(await db.scalar(
        select(func.count(ProgrammeVoyage.id)).where(ProgrammeVoyage.remarques.like(f"{DEMO_TAG}%"))
    ))


async def _activite(db: AsyncSession, ref: dict, comptes: dict, rng: random.Random) -> dict:
    today = date.today()
    now = datetime.now(UTC)
    compagnies, bateaux, routes, ports = ref["compagnies"], ref["bateaux"], ref["routes"], ref["ports"]
    bateaux_par_comp: dict[str, list[Bateau]] = {}
    for row in BATEAUX:
        bateaux_par_comp.setdefault(row[0], []).append(bateaux[row[2]])

    # Tarifs saisonniers et promotions
    for (lic, dep, arr), route in routes.items():
        db.add_all([
            TarifSaisonnier(route_id=route.id, type_saison=TypeSaison.haute, date_debut=date(today.year, 12, 15),
                            date_fin=date(today.year + 1, 1, 10), coefficient=1.2),
            TarifSaisonnier(route_id=route.id, type_saison=TypeSaison.basse, date_debut=date(today.year + 1, 3, 1),
                            date_fin=date(today.year + 1, 5, 31), coefficient=0.85),
        ])
    promos = [
        ("DEMO-TGX-001", "DEMOLAC10", TypeReduction.pourcentage, 10, -10, 60, 500, 37, "10 % sur toutes les traversées Bujumbura–Uvira"),
        ("DEMO-TGX-001", "DEMOFAMILLE", TypeReduction.montant_fixe, 5, -30, 90, None, 12, "5 USD de réduction pour les familles"),
        ("DEMO-KVN-002", "DEMOKIVU15", TypeReduction.pourcentage, 15, -5, 45, 300, 64, "Offre de fin d'année sur le lac Kivu"),
        ("DEMO-GLF-003", "DEMOCROISIERE", TypeReduction.pourcentage, 12, 0, 120, 150, 9, "Croisière Kigoma–Mpulungu"),
        ("DEMO-AML-004", "DEMOETUDIANT", TypeReduction.pourcentage, 20, -60, 200, 1000, 211, "Tarif étudiant sur présentation de la carte"),
        ("DEMO-AML-004", "DEMONOEL", TypeReduction.montant_fixe, 8, -40, -2, 200, 200, "Offre de Noël (terminée)"),
    ]
    for lic, code, type_red, valeur, debut, fin, maxi, used, desc in promos:
        if not await db.scalar(select(Promotion.id).where(Promotion.code_promo == code)):
            db.add(Promotion(
                compagnie_id=compagnies[lic].id, code_promo=code, description=desc, type_reduction=type_red,
                valeur_reduction=float(valeur), date_debut=today + timedelta(days=debut),
                date_fin=today + timedelta(days=fin), actif=fin >= 0, nombre_utilisations_max=maxi,
                nombre_utilisations=used,
            ))

    # Équipage
    postes = [PosteEquipage.capitaine, PosteEquipage.second, PosteEquipage.mecanicien, PosteEquipage.matelot,
              PosteEquipage.matelot, PosteEquipage.steward, PosteEquipage.securite]
    capitaines: dict[int, str] = {}
    for row in BATEAUX:
        bateau = bateaux[row[2]]
        for j, poste in enumerate(postes):
            nom = f"{rng.choice(PRENOMS)} {rng.choice(NOMS)}"
            if poste == PosteEquipage.capitaine:
                capitaines[bateau.id] = f"Cpt. {nom}"
            licence = poste in (PosteEquipage.capitaine, PosteEquipage.second, PosteEquipage.mecanicien)
            db.add(MembreEquipage(
                compagnie_id=bateau.compagnie_id, bateau_id=bateau.id, nom_complet=nom, poste=poste,
                telephone=f"+243 97 {rng.randint(100, 999)} {rng.randint(10, 99)} {rng.randint(10, 99)}",
                numero_licence=f"LIC-{row[2][-4:]}-{j + 1:02d}" if licence else None,
                date_expiration_licence=(today + timedelta(days=rng.randint(-20, 700))) if licence else None,
                statut=StatutEquipage.conge if j == 4 and bateau.id % 3 == 0 else StatutEquipage.actif,
            ))
    await db.flush()

    # Départs : 21 jours passés + 28 jours à venir
    voyages: list[ProgrammeVoyage] = []
    for (lic, dep, arr), route in routes.items():
        flotte = bateaux_par_comp[lic]
        for delta in range(-21, 29):
            d = today + timedelta(days=delta)
            # Lignes longues : 2 à 3 départs par semaine ; courtes : quotidiennes.
            if route.duree_estimative and route.duree_estimative > 400 and d.weekday() not in (0, 3):
                continue
            if route.duree_estimative and 240 < route.duree_estimative <= 400 and d.weekday() not in (1, 3, 5):
                continue
            horaires = HORAIRES[lic] if route.duree_estimative and route.duree_estimative <= 200 else HORAIRES[lic][:1]
            for k, h in enumerate(horaires):
                bateau = flotte[(k + delta + route.id) % len(flotte)]
                depart = _local(d, h)
                arrivee = depart + timedelta(minutes=route.duree_estimative or 120)
                capacite = bateau.capacite_passagers
                vehicules = bateau.capacite_vehicules or 0
                if arrivee < now:
                    statut = StatutVoyage.termine
                elif depart < now + timedelta(hours=48):
                    statut = StatutVoyage.confirme
                else:
                    statut = StatutVoyage.programme
                retard = annul = None
                roll = rng.random()
                if statut != StatutVoyage.termine and roll < 0.04:
                    statut, annul = StatutVoyage.annule, "Conditions météo défavorables sur le lac"
                elif statut != StatutVoyage.termine and roll < 0.09:
                    statut, retard = StatutVoyage.retarde, "Retard au chargement des marchandises"
                if delta < 0:
                    remplissage = rng.uniform(0.55, 0.95)
                elif delta < 3:
                    remplissage = rng.uniform(0.45, 0.9)
                elif delta < 10:
                    remplissage = rng.uniform(0.15, 0.6)
                else:
                    remplissage = rng.uniform(0.0, 0.25)
                vendues = int(capacite * remplissage) if statut != StatutVoyage.annule else 0
                if vendues >= capacite:
                    statut = StatutVoyage.complet
                v = ProgrammeVoyage(
                    bateau_id=bateau.id, compagnie_id=route.compagnie_id, port_depart_id=route.port_depart_id,
                    port_arrivee_id=route.port_arrivee_id, route_id=route.id,
                    date_depart_programme=depart, date_arrivee_programmee=arrivee,
                    date_depart_reel=(depart + timedelta(minutes=rng.choice([0, 5, 10, 20]))) if statut == StatutVoyage.termine else None,
                    date_arrivee_reelle=(arrivee + timedelta(minutes=rng.choice([0, 10, 15, 30]))) if statut == StatutVoyage.termine else None,
                    prix_base=route.prix_base, statut=statut,
                    places_vendues_passagers=vendues,
                    places_vendues_vehicules=min(vehicules, int(vehicules * remplissage)) if statut != StatutVoyage.annule else 0,
                    places_disponibles_passagers=capacite, places_disponibles_vehicules=vehicules,
                    capitaine_nom=capitaines.get(bateau.id), equipage_nombre=len(postes),
                    remarques=f"{DEMO_TAG} Embarquement 45 min avant le départ.",
                    retard_motif=retard, annulation_motif=annul,
                )
                db.add(v)
                voyages.append(v)
    await db.flush()

    # Réservations détaillées (un échantillon ; les places vendues restantes représentent les ventes au guichet).
    clients = comptes["clients"]
    modes = [ModePaiement.mobile_money] * 6 + [ModePaiement.especes_bord] * 2 + [ModePaiement.carte, ModePaiement.virement]
    operateurs = ["Lumicash", "Ecocash", "M-Pesa", "Airtel Money", "Orange Money"]
    reservations: list[Reservation] = []
    numero = 0
    candidats = [v for v in voyages if v.statut != StatutVoyage.annule and v.places_vendues_passagers > 0]
    rng.shuffle(candidats)
    for v in candidats[:260]:
        for _ in range(rng.randint(1, 2)):
            numero += 1
            client = rng.choice(clients)
            nb = min(rng.choice([1, 1, 1, 2, 2, 3, 4]), max(v.places_vendues_passagers, 1))
            depart = v.date_depart_programme
            date_resa = depart - timedelta(days=rng.uniform(0.2, 12), hours=rng.uniform(0, 10))
            if date_resa > now:
                date_resa = now - timedelta(hours=rng.uniform(1, 30))
            futur = depart > now
            r_roll = rng.random()
            if not futur:
                statut = StatutReservation.termine if r_roll < 0.86 else (StatutReservation.annule if r_roll < 0.94 else StatutReservation.no_show)
            else:
                statut = StatutReservation.confirme if r_roll < 0.72 else (StatutReservation.en_attente if r_roll < 0.9 else StatutReservation.annule)
            montant = round(v.prix_base * nb, 2)
            mode_resa = ReservationMode.moi_meme if nb == 1 else ReservationMode.moi_et_autres
            r = Reservation(
                reference_reservation=f"DEMO-{numero:05d}",
                utilisateur_id=client.id, voyage_id=v.id, type_reservation=TypeReservation.passager,
                reservation_mode=mode_resa, montant_total=montant, date_reservation=date_resa,
                date_expiration_paiement=date_resa + timedelta(minutes=30) if statut == StatutReservation.en_attente else None,
                nombre_passagers=nb, statut_reservation=statut,
                date_annulation=(date_resa + timedelta(hours=rng.uniform(1, 20))) if statut == StatutReservation.annule else None,
                raison_annulation="Changement de programme du voyageur" if statut == StatutReservation.annule else None,
                frais_annulation=round(montant * 0.25, 2) if statut == StatutReservation.annule else None,
            )
            db.add(r)
            reservations.append(r)
            r._demo_client = client  # type: ignore[attr-defined]
            r._demo_voyage = v  # type: ignore[attr-defined]
    await db.flush()

    for r in reservations:
        client, v = r._demo_client, r._demo_voyage  # type: ignore[attr-defined]
        for i in range(r.nombre_passagers):
            nom = client.nom_complet if i == 0 else f"{rng.choice(PRENOMS)} {client.nom_complet.split(' ')[-1]}"
            db.add(ReservationPassager(
                reservation_id=r.id, nom_complet=nom, email=client.email if i == 0 else None,
                telephone=client.numero_telephone if i == 0 else None, is_principal=i == 0,
                date_enregistrement=r.date_reservation,
            ))
        mode = rng.choice(modes)
        if r.statut_reservation == StatutReservation.en_attente:
            p_statut = StatutPaiement.initie if rng.random() < 0.7 else StatutPaiement.echoue
        elif r.statut_reservation == StatutReservation.annule:
            p_statut = StatutPaiement.rembourse if rng.random() < 0.6 else StatutPaiement.echoue
        else:
            p_statut = StatutPaiement.reussi
        prefix = {"mobile_money": "MM", "carte": "CB", "virement": "VIR", "especes_bord": "CASH"}[mode.value]
        db.add(Paiement(
            reservation_id=r.id, montant=r.montant_total, mode_paiement=mode, statut=p_statut,
            reference_transaction=f"DEMO-{prefix}-{r.reference_reservation[5:]}",
            date_paiement=(r.date_reservation + timedelta(minutes=rng.randint(2, 25))) if p_statut in (StatutPaiement.reussi, StatutPaiement.rembourse) else None,
            telephone_mobile=client.numero_telephone if mode == ModePaiement.mobile_money else None,
            operateur_mobile=rng.choice(operateurs) if mode == ModePaiement.mobile_money else None,
            derniers_chiffres_carte=f"{rng.randint(0, 9999):04d}" if mode == ModePaiement.carte else None,
            message_erreur="Solde insuffisant" if p_statut == StatutPaiement.echoue else None,
        ))
        if r.statut_reservation in (StatutReservation.confirme, StatutReservation.termine, StatutReservation.no_show):
            numero_ticket, _payload, sig, qr = build_global_ticket(r.id, r.reference_reservation)
            embarque = r.statut_reservation == StatutReservation.termine
            db.add(Ticket(
                reservation_id=r.id, numero_ticket=numero_ticket, qr_code=qr, qr_payload=qr, qr_signature=sig,
                embarque=embarque,
                date_embarquement=(v.date_depart_programme - timedelta(minutes=rng.randint(10, 40))) if embarque else None,
            ))
    await db.flush()

    # Colis
    statuts_colis = [StatutColis.livre] * 5 + [StatutColis.arrive, StatutColis.en_transit, StatutColis.enregistre, StatutColis.annule]
    for i in range(1, 49):
        v = rng.choice([x for x in voyages if x.statut != StatutVoyage.annule])
        futur = v.date_depart_programme > now
        statut = StatutColis.enregistre if futur else rng.choice(statuts_colis)
        if not futur and statut == StatutColis.enregistre:
            statut = StatutColis.livre
        poids = Decimal(str(round(rng.uniform(1.5, 180), 1)))
        lic = next(c["licence"] for c in COMPAGNIES if compagnies[c["licence"]].id == v.compagnie_id)
        db.add(Colis(
            code_suivi=f"COL-DEMO{i:04d}", compagnie_id=v.compagnie_id, voyage_id=v.id,
            port_depart_id=v.port_depart_id, port_arrivee_id=v.port_arrivee_id,
            expediteur_nom=f"{rng.choice(PRENOMS)} {rng.choice(NOMS)}", expediteur_telephone=f"+257 79 {rng.randint(100000, 999999)}",
            destinataire_nom=f"{rng.choice(PRENOMS)} {rng.choice(NOMS)}", destinataire_telephone=f"+243 99 {rng.randint(1000000, 9999999)}",
            description=rng.choice(DESCRIPTIONS_COLIS), poids_kg=poids,
            valeur_declaree=Decimal(str(rng.choice([50, 120, 300, 650, 1200]))),
            prix=Decimal(str(round(4 + float(poids) * 0.35, 2))), statut=statut,
            date_livraison=(v.date_arrivee_programmee + timedelta(hours=rng.randint(1, 20))) if statut == StatutColis.livre else None,
            enregistre_par_id=rng.choice(comptes["agents"][lic]).id,
            notes="Fragile, manipuler avec soin" if i % 7 == 0 else None,
        ))

    # Notifications
    for r in reservations[-120:]:
        client = r._demo_client  # type: ignore[attr-defined]
        types = [TypeNotification.reservation]
        if r.statut_reservation in (StatutReservation.confirme, StatutReservation.termine):
            types += [TypeNotification.paiement, TypeNotification.billet]
        if r._demo_voyage.statut == StatutVoyage.retarde:  # type: ignore[attr-defined]
            types.append(TypeNotification.voyage)
        for k, t in enumerate(types):
            titre, message = TITRES_NOTIF[t]
            db.add(Notification(
                utilisateur_id=client.id, type=t, titre=titre, message=message.format(ref=r.reference_reservation),
                lien="/client/reservations", lu=r.date_reservation < now - timedelta(days=2),
                date_creation=r.date_reservation + timedelta(minutes=5 * k),
            ))
    for lic, admin in comptes["admins"].items():
        db.add_all([
            Notification(utilisateur_id=admin.id, type=TypeNotification.info, titre="Bienvenue sur Safari",
                         message="Votre espace compagnie est prêt : programme, réservations, colis et équipage.",
                         lu=True, date_creation=now - timedelta(days=20)),
            Notification(utilisateur_id=admin.id, type=TypeNotification.voyage, titre="Licence d'équipage à renouveler",
                         message="Une licence de votre équipage expire dans moins de 30 jours.",
                         lien="/agency/equipage", lu=False, date_creation=now - timedelta(hours=6)),
        ])

    # Journal d'activité
    actions = [
        ("Connexion au back-office", NiveauLog.INFO), ("Création d'un départ", NiveauLog.INFO),
        ("Modification d'un tarif saisonnier", NiveauLog.INFO), ("Enregistrement d'un colis", NiveauLog.INFO),
        ("Annulation d'un départ", NiveauLog.WARNING), ("Échec de connexion", NiveauLog.WARNING),
        ("Scan d'un billet déjà utilisé", NiveauLog.WARNING), ("Erreur de paiement mobile", NiveauLog.ERROR),
    ]
    staff = list(comptes["admins"].values()) + [a for group in comptes["agents"].values() for a in group]
    for i in range(80):
        action, niveau = rng.choices(actions, weights=[30, 15, 6, 15, 3, 4, 3, 2])[0]
        db.add(Journal(
            utilisateur_id=rng.choice(staff).id, action=action,
            ip_adresse=f"41.{rng.randint(70, 79)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}",
            details=f"{DEMO_TAG} {action}", niveau_log=niveau,
            date_creation=now - timedelta(minutes=rng.randint(10, 60 * 24 * 30)),
        ))

    await db.flush()
    return {"voyages": len(voyages), "reservations": len(reservations)}


async def seed_demo(db: AsyncSession) -> dict:
    """Ajoute les données de démonstration manquantes. Renvoie un résumé."""
    rng = random.Random(20261227)
    ref = await _referentiel(db)
    comptes = await _comptes(db, ref["compagnies"], rng)
    summary = {"compagnies": len(ref["compagnies"]), "ports": len(ref["ports"]), "bateaux": len(ref["bateaux"]),
               "comptes": len(comptes["clients"]) + len(comptes["admins"]) + 2 * len(comptes["agents"])}
    if await _deja_seedee(db):
        summary["activite"] = "déjà présente"
    else:
        summary.update(await _activite(db, ref, comptes, rng))
    await db.commit()
    return summary


async def run_demo_seed() -> None:
    """Point d'entrée du démarrage (SEED_DEMO=true). N'interrompt jamais l'API."""
    from app.database import async_session_maker

    try:
        async with async_session_maker() as db:
            summary = await seed_demo(db)
        print(f"✅ Données de démonstration : {summary}")
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ Données de démonstration non créées : {exc!r}")
