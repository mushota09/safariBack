"""Outils communs aux routes du back-office."""
from math import ceil
from typing import Optional

from fastapi import HTTPException, status

from app.models.utilisateur import Utilisateur


def enum_value(value):
    return getattr(value, "value", value)


def is_super(user: Utilisateur) -> bool:
    return bool(user.is_superuser or enum_value(user.role) == "super_admin")


def read_scope(user: Utilisateur, compagnie_id: Optional[int]) -> Optional[int]:
    """Compagnie à filtrer en lecture, ou None pour toutes (super admin seulement)."""
    if is_super(user):
        return compagnie_id
    if user.compagnie_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Compte non rattaché à une compagnie")
    return user.compagnie_id


def write_company(user: Utilisateur, compagnie_id: Optional[int]) -> int:
    """Compagnie d'une création : la sienne, ou celle choisie par un super admin."""
    if is_super(user):
        if not compagnie_id:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choisissez une compagnie")
        return compagnie_id
    if user.compagnie_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Compte non rattaché à une compagnie")
    return user.compagnie_id


def ensure_owned(user: Utilisateur, compagnie_id: int) -> None:
    if not is_super(user) and user.compagnie_id != compagnie_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Introuvable")


def page(items: list, total: int, page_no: int, page_size: int) -> dict:
    pages = max(1, ceil(total / page_size)) if page_size else 1
    return {
        "items": items,
        "total": total,
        "page": page_no,
        "page_size": page_size,
        "total_pages": pages,
        "has_next": page_no < pages,
        "has_prev": page_no > 1,
    }
