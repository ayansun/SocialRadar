"""Application settings read from environment variables (and a .env file)."""

import os

from dotenv import load_dotenv

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
# Set only after verifying Free Tier and no billing account in Google AI Studio.
GEMINI_FREE_TIER_CONFIRMED = os.getenv("GEMINI_FREE_TIER_CONFIRMED", "false").lower() == "true"

# Hosting providers commonly supply postgres:// or postgresql:// URLs.
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:postgres@localhost:5432/socialradar",
)
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg2://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

# --- Authentication (JWT) ---------------------------------------------------
# SECRET_KEY signs the tokens. Set a long random value in .env for real use,
# e.g. generate one with:  python -c "import secrets; print(secrets.token_hex(32))"
SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-change-me")
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").lower()
if ENVIRONMENT == "production":
    if len(SECRET_KEY.encode("utf-8")) < 32 or SECRET_KEY in {
        "dev-secret-change-me", "change-me-to-a-long-random-string"
    }:
        raise RuntimeError("Set SECRET_KEY to a random value of at least 32 bytes in production")
    if not os.getenv("DATABASE_URL"):
        raise RuntimeError("Set DATABASE_URL in production")
JWT_ALGORITHM = "HS256"
BCRYPT_ROUNDS = int(os.getenv("BCRYPT_ROUNDS", "12"))  # tests use a lower value (faster)
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
if not 4 <= BCRYPT_ROUNDS <= 16:
    raise RuntimeError("BCRYPT_ROUNDS must be between 4 and 16")
if ENVIRONMENT == "production" and BCRYPT_ROUNDS < 12:
    raise RuntimeError("BCRYPT_ROUNDS must be at least 12 in production")
if ACCESS_TOKEN_EXPIRE_MINUTES < 1:
    raise RuntimeError("ACCESS_TOKEN_EXPIRE_MINUTES must be positive")
