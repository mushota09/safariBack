"""Configuration settings for Safari Fast application.

All sensitive values MUST come from environment variables.
Never hardcode secrets in this file.
"""
from typing import List
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore"
    )

    # Database - MUST be set in .env
    DATABASE_URL: str
    DATABASE_ECHO: bool = False

    # Redis (facultatif : sans adresse, le cache est simplement désactivé)
    REDIS_URL: str = ""
    REDIS_CACHE_TTL: int = 60

    # JWT - MUST be set in .env
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Email - MUST be set in .env
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    SMTP_TLS: bool = True

    # Application
    APP_NAME: str = "Safari Fast - Réservation de Billets de Bateau"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False  # Default to False for security
    ALLOWED_ORIGINS: str = "http://localhost:3000"

    # Crée les tables manquantes au démarrage (aucune migration Alembic n'existe encore).
    DB_AUTO_CREATE: bool = False

    # Premier compte super administrateur, créé au démarrage s'il n'existe aucun super admin.
    BOOTSTRAP_ADMIN_EMAIL: str = ""
    BOOTSTRAP_ADMIN_PASSWORD: str = ""

    # Données de démonstration (app/demo_seed.py), ajoutées au démarrage si true.
    SEED_DEMO: bool = False

    # Réservation
    RESERVATION_EXPIRATION_MINUTES: int = 30

    # Rate Limiting
    RATE_LIMIT_PER_MINUTE: int = 100

    # Files
    UPLOAD_DIR: str = "uploads"
    PDF_DIR: str = "pdfs"
    QR_CODE_DIR: str = "qrcodes"

    # Embarquement : clés des terminaux internes, séparées par des virgules.
    # Vide par défaut : seule la connexion d'un compte du back-office est acceptée.
    EMBARQUEMENT_API_KEYS: str = ""

    # Paiement
    PAIEMENT_SUCCESS_RATE: float = 0.95

    # Adresse du front, utilisée pour le retour de la connexion Google.
    FRONTEND_URL: str = "http://localhost:3000"

    # Google OAuth - MUST be set in .env
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""

    @field_validator("DATABASE_URL")
    @classmethod
    def _async_driver(cls, v: str) -> str:
        """Accepte les adresses postgres:// des hébergeurs et force le pilote asyncpg."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+asyncpg://" + v[len(prefix):]
        return v

    @property
    def smtp_enabled(self) -> bool:
        return bool(self.SMTP_HOST and self.SMTP_FROM)

    @property
    def google_enabled(self) -> bool:
        return bool(self.GOOGLE_CLIENT_ID and self.GOOGLE_CLIENT_SECRET and self.GOOGLE_REDIRECT_URI)

    @property
    def embarquement_api_keys_list(self) -> List[str]:
        """Clés API d'embarquement configurées (aucune par défaut)."""
        return [k.strip() for k in self.EMBARQUEMENT_API_KEYS.split(",") if k.strip()]

    @property
    def allowed_origins_list(self) -> List[str]:
        """Parse ALLOWED_ORIGINS string into a list."""
        return [origin.strip().rstrip("/") for origin in self.ALLOWED_ORIGINS.split(",") if origin.strip()]


settings = Settings()
