# 🚢 Safari Fast - Réservation de Billets de Bateau

API complète de réservation de billets de bateau avec FastAPI, SQLAlchemy 2.0 asynchrone, WebSockets, Redis et PostgreSQL.

**Frontend React inclus** avec géolocalisation, recherche intelligente et authentification Google OAuth.

## 🎯 Fonctionnalités

### Backend
- ✅ **Authentification JWT** complète (register, login, refresh)
- ✅ **Google OAuth 2.0** pour connexion simplifiée
- ✅ **CRUD complet** pour tous les modules
- ✅ **Système d'expand** pour charger les relations dynamiquement
- ✅ **Recherche de traversées** avec cache Redis et streaming
- ✅ **Géolocalisation** - Endpoints pour ports et villes avec coordonnées
- ✅ **Réservations** avec verrou optimiste et expiration automatique
- ✅ **Paiement** avec simulateur et génération de tickets (PDF + QR code)
- ✅ **WebSockets** pour les mises à jour de disponibilité en temps réel
- ✅ **Embarquement** avec scan de QR code
- ✅ **Tâches périodiques** (expiration, nettoyage, etc.)
- ✅ **Rate limiting** et sécurité
- ✅ **Pagination** avec option no_pagination
- ✅ **Email** avec templates HTML professionnels

### Frontend
- ✅ **React 18** avec React Router
- ✅ **Géolocalisation automatique** pour trouver le port le plus proche
- ✅ **Recherche intelligente** par port ou ville avec autocomplete
- ✅ **Filtres avancés** (date, passagers, véhicule)
- ✅ **Google OAuth** pour authentification
- ✅ **Design professionnel** responsive (mobile/tablet/desktop)
- ✅ **Couleur primaire** #010312 (bleu foncé élégant)
- ✅ **Réservation en ligne** avec paiement simulé
- ✅ **Confirmation par email** avec billet PDF

## 📋 Prérequis

### Backend
- Python 3.11+
- PostgreSQL 14+ (ou Neon PostgreSQL)
- Redis 7+
- uv (gestionnaire de paquets Python)

### Frontend
- Node.js 18+
- npm ou yarn

## 🚀 Installation

### Configuration Rapide (Production)

Le projet est **déjà configuré** avec les valeurs de production dans `.env`.

**Voir `PRODUCTION_SETUP.md` pour la documentation complète.**

### 1. Backend

```bash
# Installer uv
pip install uv

# Installer les dépendances
uv pip install -e .

# Vérifier la configuration
python verify_production_config.py

# Initialiser la base de données
alembic upgrade head
python scripts/init_db.py

# Démarrer le serveur
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Backend disponible sur `http://localhost:8000`
Documentation API: `http://localhost:8000/docs`

### 2. Frontend

```bash
# Aller dans le dossier frontend
cd frontend

# Installer les dépendances
npm install

# Démarrer le serveur de développement
npm start
```

Frontend disponible sur `http://localhost:3000`

### Configuration Manuelle (Développement Local)

Si vous voulez utiliser PostgreSQL et Redis locaux:

### 1. Cloner le projet

```bash
git clone <repo-url>
cd compagnie_bateau_api
```

### 2. Installer uv

```bash
# Windows
pip install uv

# Linux/Mac
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 3. Installer les dépendances

```bash
uv pip install -e .
```

### 4. Configuration

Copier `.env.example` vers `.env` et configurer:

```bash
cp .env.example .env
```

Éditer `.env` avec vos paramètres.

### 5. Démarrer les services avec Docker

```bash
docker-compose up -d postgres redis
```

### 6. Initialiser la base de données

```bash
# Créer les migrations
alembic revision --autogenerate -m "Initial migration"

# Appliquer les migrations
alembic upgrade head

# Peupler avec des données de test
python scripts/init_db.py
```

### 7. Lancer l'API

```bash
uvicorn app.main:app --reload
```

L'API sera disponible sur `http://localhost:8000`

Documentation interactive: `http://localhost:8000/docs`

## ✅ Tests

Les tests tournent sur une base SQLite en mémoire, sans Postgres ni Redis :

```bash
uv sync
uv run pytest
```

Ils couvrent la connexion (client, admin avec code compagnie, jetons), les agents, l'équipage, les colis (dont le suivi public sans données personnelles) et l'embarquement limité à la compagnie de l'agent.

## ☁️ Déploiement (Render)

Le service `safari-api` démarre avec `DATABASE_URL` et `SECRET_KEY`. Redis, l'e-mail et la connexion Google sont facultatifs. `DB_AUTO_CREATE=true` crée les tables manquantes, et `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` créent le premier super administrateur s'il n'en existe aucun. Voir `render.yaml`.

## 📚 Documentation API

### Authentification

```bash
# Inscription
POST /auth/register
{
  "username": "john",
  "email": "john@example.com",
  "numero_telephone": "+33600000000",
  "password": "password123",
  "nom_complet": "John Doe"
}

# Connexion
POST /auth/login
{
  "username": "john",
  "password": "password123"
}

# Rafraîchir le token
POST /auth/refresh
{
  "refresh_token": "..."
}

# Profil utilisateur
GET /auth/me
Authorization: Bearer <access_token>
```

### Recherche de traversées

```bash
# Recherche standard (avec cache)
GET /traversees?port_depart=1&port_arrivee=2&date_min=2024-01-01&passagers=2&vehicule=true

# Streaming
GET /traversees/stream?port_depart=1&port_arrivee=2
```

### Réservations

```bash
# Créer une réservation
POST /reservations
Authorization: Bearer <access_token>
{
  "voyage_id": 1,
  "type_reservation": "passager",
  "nombre_passagers": 2,
  "vehicule_inclus": false
}

# Mes réservations
GET /reservations
Authorization: Bearer <access_token>

# Annuler une réservation
POST /reservations/{id}/cancel
Authorization: Bearer <access_token>
{
  "raison": "Changement de plans"
}
```

### Paiement

```bash
# Payer une réservation
POST /paiements
Authorization: Bearer <access_token>
{
  "reservation_id": 1,
  "mode_paiement": "carte",
  "numero_carte": "4111111111111111",
  "cvv": "123",
  "date_expiration": "12/25"
}
```

### WebSocket (Disponibilité en temps réel)

```javascript
const ws = new WebSocket('ws://localhost:8000/ws/disponibilite/1');

ws.onmessage = (event) => {
  const data = JSON.parse(event.data);
  console.log('Mise à jour:', data);
};

// Heartbeat
setInterval(() => {
  ws.send('ping');
}, 30000);
```

### Embarquement

```bash
# Scanner un billet (compte admin compagnie ou super admin connecté)
POST /embarquement/scan/{numero_ticket}
Authorization: Bearer <access_token>

# Vérifier un billet depuis un terminal interne
# (clé définie dans la variable EMBARQUEMENT_API_KEYS, jamais dans le code)
GET /embarquement/verify/{numero_ticket}
X-API-Key: <clé du terminal>
```

## 🔧 Système d'Expand

Chargez dynamiquement les relations avec le paramètre `expand`:

```bash
# Charger les bateaux d'une compagnie
GET /compagnies/1?expand=bateaux

# Charger plusieurs relations
GET /compagnies/1?expand=bateaux,routes,promotions

# Relations imbriquées
GET /compagnies/1?expand=bateaux.niveaux,routes.port_depart
```

## 📄 Pagination

Toutes les listes supportent la pagination:

```bash
# Avec pagination (défaut)
GET /compagnies?page=1&page_size=20

# Sans pagination (tous les résultats)
GET /compagnies?no_pagination=true
```

## 🔐 Sécurité

- JWT avec tokens d'accès et de rafraîchissement
- Mots de passe hashés avec bcrypt
- Rate limiting (100 req/min par IP)
- Clés API pour les endpoints sensibles
- CORS configuré
- Validation Pydantic

## 🧪 Tests

```bash
# Installer les dépendances de dev
uv pip install -e ".[dev]"

# Lancer les tests
pytest

# Avec couverture
pytest --cov=app --cov-report=html
```

## 📊 Architecture

```
app/
├── main.py                 # Point d'entrée FastAPI
├── config.py              # Configuration
├── database.py            # Connexion DB
├── redis_client.py        # Client Redis
├── dependencies.py        # Dépendances (auth, etc.)
├── websocket_manager.py   # Gestionnaire WebSocket
├── models/                # Modèles SQLAlchemy
│   ├── base.py
│   ├── utilisateur.py
│   ├── geographie.py
│   ├── compagnie.py
│   ├── route.py
│   ├── voyage.py
│   ├── reservation.py
│   ├── paiement.py
│   ├── ticket.py
│   ├── journal.py
│   ├── document.py
│   └── promotion.py
├── modules/               # Modules métier
│   ├── auth/
│   ├── compagnie/
│   ├── traversee/
│   ├── reservation/
│   ├── paiement/
│   ├── embarquement/
│   └── websocket/
├── services/              # Services transverses
│   ├── email.py
│   ├── paiement_simulateur.py
│   ├── pdf_generator.py
│   └── qrcode.py
├── tasks/                 # Tâches périodiques
│   └── scheduler.py
└── utils/                 # Utilitaires
    ├── expand.py
    └── pagination.py
```

## 🔄 Tâches périodiques

- **Expiration des réservations** : Toutes les minutes
- **Mise à jour des statuts** : Toutes les 10 minutes
- **Nettoyage des logs** : Tous les jours à 3h

## 🐳 Docker

```bash
# Démarrer tous les services
docker-compose up -d

# Voir les logs
docker-compose logs -f api

# Arrêter
docker-compose down
```

## 📝 Credentials par défaut

Après `python scripts/init_db.py`:

- **Admin**: `username=admin`, `password=admin123`
- **User**: `username=testuser`, `password=test123`

## ⚡ Démarrage Rapide (TL;DR)

```bash
# Backend
pip install uv
uv pip install -e .
python verify_production_config.py
alembic upgrade head
python scripts/init_db.py
uvicorn app.main:app --reload

# Frontend (nouveau terminal)
cd frontend
npm install
npm start
```

Ouvrir `http://localhost:3000` dans votre navigateur.

## 📚 Documentation Complète

- **`PRODUCTION_SETUP.md`** - Configuration production détaillée
- **`FEATURES.md`** - Liste complète des fonctionnalités
- **`EXAMPLES.md`** - Exemples d'utilisation de l'API
- **`DEPLOYMENT.md`** - Guide de déploiement
- **`http://localhost:8000/docs`** - Documentation API interactive (Swagger)

## 🔍 Vérification de la Configuration

Utilisez le script de vérification pour tester toutes les connexions:

```bash
python verify_production_config.py
```

Ce script vérifie:
- ✅ Connexion PostgreSQL (Neon)
- ✅ Connexion Redis
- ✅ Configuration Email (Gmail SMTP)
- ✅ Configuration Google OAuth
- ✅ Configuration JWT
- ✅ Import des modèles et routers
- ✅ Import des services

## 🤝 Contribution

1. Fork le projet
2. Créer une branche (`git checkout -b feature/amazing`)
3. Commit (`git commit -m 'Add amazing feature'`)
4. Push (`git push origin feature/amazing`)
5. Ouvrir une Pull Request

## 📄 Licence

MIT

## 👨‍💻 Auteur

Développé avec ❤️ pour la gestion de réservations de billets de bateau

## ✉️ E-mails (facultatif)

Sans SMTP, l'API fonctionne : les notifications restent visibles dans l'application,
le lien « mot de passe oublié » est écrit dans les journaux du serveur, et un admin
peut générer un lien de réinitialisation depuis le back-office (écran Agents).

Pour envoyer de vrais e-mails, renseigner dans Render :

| Variable | Exemple |
|---|---|
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `587` (ou `465` en TLS direct) |
| `SMTP_USER` | adresse du compte d'envoi |
| `SMTP_PASSWORD` | mot de passe d'application du compte |
| `SMTP_FROM` | `Safari <adresse@domaine>` |
| `FRONTEND_URL` | `https://safari-front.vercel.app` (liens des e-mails) |


## Données de démonstration

`app/demo_seed.py` ajoute un jeu de données réaliste (Grands Lacs : 4 compagnies, 8 bateaux, 12 ports,
19 lignes, environ 7 semaines de départs, réservations payées, billets signés, colis, équipage,
promotions, notifications, journal).

- Sur Render : mettre `SEED_DEMO=true`, l'ajout se fait au démarrage.
- En local : `python -m scripts.seed_demo`.

Le script est idempotent et ne supprime ni ne modifie rien en dehors des données marquées démo
(licences `DEMO-…`, comptes `@demo.safari.app`, réservations `DEMO-…`, colis `COL-DEMO…`).
Les comptes de démonstration prennent le mot de passe `DEMO_ACCOUNTS_PASSWORD` s'il est défini
(12 caractères minimum), sinon un mot de passe aléatoire : un administrateur peut alors générer
un lien de réinitialisation depuis l'écran Agents.
