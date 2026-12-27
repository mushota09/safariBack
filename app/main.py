from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from app.config import settings
from app.database import init_db, close_db
from app.bootstrap import bootstrap_super_admin
from app.redis_client import redis_client

# Import all models to register them with SQLAlchemy
from app.models import *

# Import des routers
from app.modules.auth.router import router as auth_router
from app.modules.compagnie.router import router as compagnie_router
from app.modules.compagnie.galerie_router import router as galerie_bateau_router
from app.modules.bateau.router import router as bateau_router
from app.modules.traversee.router import router as traversee_router
from app.modules.reservation.router import router as reservation_router
from app.modules.paiement.router import router as paiement_router
from app.modules.embarquement.router import router as embarquement_router
from app.modules.websocket.router import router as websocket_router
from app.modules.geographie.router import router as geographie_router
from app.modules.admin.router import router as admin_router
from app.modules.admin.agents import router as admin_agents_router
from app.modules.admin.equipage import router as admin_equipage_router
from app.modules.admin.colis import router as admin_colis_router, public_router as colis_router
from app.modules.admin.programme import router as admin_programme_router
from app.modules.admin.tarifs import router as admin_tarifs_router, public_router as promotions_router
from app.modules.admin.journal import router as admin_journal_router
from app.modules.auth.reset import router as reset_router, admin_router as admin_comptes_router
from app.modules.notification.router import router as notifications_router
from app.modules.public.router import router as public_router
from app.services.journal import JournalMiddleware

# Import des tâches périodiques
from app.tasks.scheduler import start_scheduler, stop_scheduler


# Rate limiter
limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Gestion du cycle de vie de l'application"""
    # Startup
    print("🚀 Starting application...")

    # Connexion à Redis
    await redis_client.connect()
    print("✅ Redis connected" if redis_client.redis else "ℹ️ Redis désactivé")

    # Initialiser la base de données (tables manquantes uniquement)
    if settings.DEBUG or settings.DB_AUTO_CREATE:
        await init_db()
        print("✅ Database initialized")

    await bootstrap_super_admin()

    if settings.SEED_DEMO:
        from app.demo_seed import run_demo_seed

        await run_demo_seed()

    # Démarrer le scheduler
    start_scheduler()
    print("✅ Scheduler started")

    yield

    # Shutdown
    print("🛑 Shutting down application...")

    # Arrêter le scheduler
    stop_scheduler()
    print("✅ Scheduler stopped")

    # Fermer les connexions
    await redis_client.disconnect()
    await close_db()
    print("✅ Connections closed")


# Créer l'application
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="API complète de réservation de billets de bateau",
    lifespan=lifespan
)

# Rate limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Journal d'activité (écritures du back-office)
app.add_middleware(JournalMiddleware)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Routes de santé
@app.get("/")
async def root():
    return {
        "message": "Compagnie Bateau API",
        "version": settings.APP_VERSION,
        "status": "running"
    }


@app.get("/health")
async def health_check():
    """Vérification de santé de l'API"""
    return {
        "status": "healthy",
        "redis": "connected" if redis_client.redis else "disconnected"
    }


# Enregistrer les routers
app.include_router(auth_router)
app.include_router(compagnie_router)
app.include_router(bateau_router)
app.include_router(galerie_bateau_router)
app.include_router(traversee_router)
app.include_router(reservation_router)
app.include_router(paiement_router)
app.include_router(embarquement_router)
app.include_router(websocket_router)
app.include_router(geographie_router)
app.include_router(admin_router)
app.include_router(admin_agents_router)
app.include_router(admin_equipage_router)
app.include_router(admin_colis_router)
app.include_router(admin_programme_router)
app.include_router(admin_tarifs_router)
app.include_router(promotions_router)
app.include_router(admin_journal_router)
app.include_router(reset_router)
app.include_router(admin_comptes_router)
app.include_router(notifications_router)
app.include_router(public_router)
app.include_router(colis_router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.DEBUG
    )
