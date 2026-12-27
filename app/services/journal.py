"""Journal d'activité : qui a fait quoi, quand et depuis où.

- ``journaliser`` ajoute une ligne dans la session courante (le commit de
  l'appelant l'enregistre) ;
- ``JournalMiddleware`` trace toutes les écritures réussies du back-office
  (création, modification, suppression), les accès refusés et les erreurs
  serveur, sans lire le corps des requêtes.
"""
import re
from typing import Optional

from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.journal import Journal, NiveauLog

# (méthode, motif du chemin, libellé). Le premier motif qui correspond gagne.
_ACTIONS: list[tuple[str, re.Pattern, str]] = [
    (m, re.compile(p), label)
    for m, p, label in [
        ("POST", r"^/admin/voyages$", "Programmation de départ"),
        ("PUT", r"^/admin/voyages/\d+$", "Modification de départ"),
        ("DELETE", r"^/admin/voyages/\d+$", "Suppression de départ"),
        ("POST", r"^/admin/routes$", "Création de route"),
        ("PUT", r"^/admin/routes/\d+$", "Modification de route"),
        ("DELETE", r"^/admin/routes/\d+$", "Suppression de route"),
        ("POST", r"^/admin/tarifs$", "Création de saison tarifaire"),
        ("PUT", r"^/admin/tarifs/\d+$", "Modification de saison tarifaire"),
        ("DELETE", r"^/admin/tarifs/\d+$", "Suppression de saison tarifaire"),
        ("POST", r"^/admin/promotions$", "Création de code promo"),
        ("PUT", r"^/admin/promotions/\d+$", "Modification de code promo"),
        ("DELETE", r"^/admin/promotions/\d+$", "Suppression de code promo"),
        ("POST", r"^/admin/agents$", "Création d'agent"),
        ("PUT", r"^/admin/agents/\d+$", "Modification d'agent"),
        ("DELETE", r"^/admin/agents/\d+$", "Suppression d'agent"),
        ("POST", r"^/admin/equipage$", "Ajout à l'équipage"),
        ("PUT", r"^/admin/equipage/\d+$", "Modification d'équipage"),
        ("DELETE", r"^/admin/equipage/\d+$", "Retrait de l'équipage"),
        ("POST", r"^/admin/colis$", "Enregistrement de colis"),
        ("PUT", r"^/admin/colis/\d+$", "Mise à jour de colis"),
        ("DELETE", r"^/admin/colis/\d+$", "Suppression de colis"),
        ("POST", r"^/admin/utilisateurs/.*reset", "Lien de réinitialisation généré"),
        ("POST", r"^/compagnies/?$", "Création de compagnie"),
        ("PUT", r"^/compagnies/\d+$", "Modification de compagnie"),
        ("DELETE", r"^/compagnies/\d+$", "Suppression de compagnie"),
        ("POST", r"^/bateaux/?$", "Création de bateau"),
        ("PUT", r"^/bateaux/\d+/structure$", "Modification de la structure d'un bateau"),
        ("PUT", r"^/bateaux/\d+$", "Modification de bateau"),
        ("DELETE", r"^/bateaux/\d+$", "Suppression de bateau"),
        ("POST", r"^/bateaux/\d+/galerie", "Ajout de photo de bateau"),
        ("PUT", r"^/bateaux/\d+/galerie", "Modification de photo de bateau"),
        ("DELETE", r"^/bateaux/\d+/galerie", "Suppression de photo de bateau"),
        ("POST", r"^/embarquement/scan", "Embarquement validé"),
        ("POST", r"^/auth/change-password$", "Changement de mot de passe"),
        ("POST", r"^/auth/reset-password$", "Mot de passe réinitialisé"),
        ("PUT", r"^/auth/me$", "Mise à jour du profil"),
        ("POST", r"^/reservations/\d+/cancel$", "Annulation de réservation"),
    ]
]

_MUTATIONS = {"POST", "PUT", "PATCH", "DELETE"}
_SKIP = ("/auth/login", "/auth/admin/login", "/auth/refresh", "/auth/register", "/auth/forgot-password")


def libelle(method: str, path: str) -> Optional[str]:
    for m, pattern, label in _ACTIONS:
        if m == method and pattern.search(path):
            return label
    return None


def client_ip(scope_or_request) -> Optional[str]:
    headers = dict(scope_or_request.get("headers") or []) if isinstance(scope_or_request, dict) else None
    if headers is not None:
        fwd = headers.get(b"x-forwarded-for")
        if fwd:
            return fwd.decode().split(",")[0].strip()[:50]
        client = scope_or_request.get("client")
        return client[0][:50] if client else None
    fwd = scope_or_request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()[:50]
    return scope_or_request.client.host[:50] if scope_or_request.client else None


def journaliser(
    db: AsyncSession,
    action: str,
    utilisateur_id: Optional[int] = None,
    details: Optional[str] = None,
    niveau: NiveauLog = NiveauLog.INFO,
    ip: Optional[str] = None,
) -> None:
    db.add(Journal(
        utilisateur_id=utilisateur_id,
        action=action[:200],
        details=(details or None) and details[:2000],
        niveau_log=niveau,
        ip_adresse=ip,
    ))


def _user_id_from(headers: dict) -> Optional[int]:
    auth = headers.get(b"authorization", b"").decode()
    if not auth.lower().startswith("bearer "):
        return None
    try:
        payload = jwt.decode(auth[7:], settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") not in (None, "access"):
            return None
        return int(payload.get("sub"))
    except (JWTError, TypeError, ValueError):
        return None


class JournalMiddleware:
    """Middleware ASGI : n'intervient que sur les requêtes d'écriture."""

    def __init__(self, app, session_factory=None):
        self.app = app
        self._session_factory = session_factory

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in _MUTATIONS or scope["path"].startswith(_SKIP):
            return await self.app(scope, receive, send)

        status_code = 500

        async def capture(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            await self._record(scope, status_code)

    async def _record(self, scope, status_code: int) -> None:
        method, path = scope["method"], scope["path"]
        label = libelle(method, path)
        if status_code < 400:
            if label is None:
                return  # écriture sans intérêt pour l'audit (ex. création de réservation client)
            niveau = NiveauLog.INFO
        elif status_code in (401, 403):
            niveau = NiveauLog.WARNING
            label = f"Accès refusé : {label or method + ' ' + path}"
        elif status_code >= 500:
            niveau = NiveauLog.ERROR
            label = f"Erreur serveur : {label or method + ' ' + path}"
        else:
            return  # erreurs de saisie : pas d'intérêt pour l'audit

        headers = dict(scope.get("headers") or [])
        gen = self._factory(scope)()
        try:
            db = await gen.__anext__()
            journaliser(
                db, label,
                utilisateur_id=_user_id_from(headers),
                details=f"{method} {path} → {status_code}",
                niveau=niveau,
                ip=client_ip(scope),
            )
            await db.commit()
        except Exception as exc:  # le journal ne doit jamais casser une requête
            print(f"Journal non enregistré : {exc}")
        finally:
            await gen.aclose()

    def _factory(self, scope):
        from app.database import get_db

        if self._session_factory:
            return self._session_factory
        app = scope.get("app")
        return app.dependency_overrides.get(get_db, get_db) if app else get_db
