from pydantic import BaseModel, EmailStr, Field, field_validator
from datetime import date, datetime
from typing import Optional


class UserRegister(BaseModel):
    email: EmailStr
    nom_complet: str = Field(..., min_length=2, max_length=200)
    numero_telephone: str = Field(..., min_length=10, max_length=20)
    password: str = Field(..., min_length=6)
    date_naissance: date
    langue_preferee: str = "fr"


class UserLogin(BaseModel):
    username: str
    password: str


class AdminLogin(BaseModel):
    email: EmailStr
    password: str
    company_code: str = Field(..., min_length=2, max_length=50)


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class TokenRefresh(BaseModel):
    refresh_token: str


class UserResponse(BaseModel):
    id: int
    username: str
    email: str
    numero_telephone: Optional[str]
    nom_complet: Optional[str]
    photo_profil: Optional[str]
    date_naissance: Optional[date]
    langue_preferee: str
    is_active: bool
    is_superuser: bool
    notification_email: bool
    notification_sms: bool
    role: str = "client"
    compagnie_id: Optional[int] = None
    date_creation: Optional[datetime] = None

    @field_validator("role", mode="before")
    @classmethod
    def _role_as_str(cls, value):
        """Expose le rôle en texte (client, admin_compagnie, super_admin)."""
        return getattr(value, "value", value) or "client"

    class Config:
        from_attributes = True


class PasswordChange(BaseModel):
    old_password: str
    new_password: str = Field(..., min_length=6)


class CompleteProfile(BaseModel):
    numero_telephone: str = Field(..., min_length=8, max_length=20)
    date_naissance: date



class ProfileUpdate(BaseModel):
    """Champs du profil que l'utilisateur peut modifier lui-même."""
    nom_complet: Optional[str] = Field(None, min_length=2, max_length=200)
    numero_telephone: Optional[str] = Field(None, min_length=8, max_length=20)
    photo_profil: Optional[str] = Field(None, max_length=500)
    langue_preferee: Optional[str] = Field(None, min_length=2, max_length=5)
    notification_email: Optional[bool] = None
    notification_sms: Optional[bool] = None

    @field_validator("photo_profil")
    @classmethod
    def _photo_is_url(cls, value):
        if value and not value.startswith(("https://", "http://")):
            raise ValueError("La photo doit être une adresse http(s)")
        return value
