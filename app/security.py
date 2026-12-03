"""Password hashing and JWT helpers. No database or HTTP code here."""

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.config import ACCESS_TOKEN_EXPIRE_MINUTES, BCRYPT_ROUNDS, JWT_ALGORITHM, SECRET_KEY


def hash_password(password: str) -> str:
    """Return a salted bcrypt hash. The plain password is never stored."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(password: str, hashed_password: str) -> bool:
    # Login is form input, so it does not pass UserCreate's byte-length
    # validation. bcrypt rejects (or used to truncate) values over 72 bytes.
    encoded = password.encode("utf-8")
    if len(encoded) > 72:
        return False
    try:
        return bcrypt.checkpw(encoded, hashed_password.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int) -> str:
    """JWT with the user id in `sub` and an expiration time in `exp`."""
    expires = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": str(user_id), "exp": expires}
    return jwt.encode(payload, SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> int | None:
    """Return the user id from a valid token, or None if it is invalid or expired."""
    try:
        payload = jwt.decode(
            token, SECRET_KEY, algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        subject = payload["sub"]
        if not isinstance(subject, str) or not subject.isascii() or not subject.isdecimal():
            return None
        # Match the PostgreSQL INTEGER primary key and reject malformed IDs
        # before passing them to a database driver.
        if len(subject) > 10:
            return None
        user_id = int(subject)
        return user_id if 0 < user_id <= 2_147_483_647 else None
    except (jwt.PyJWTError, KeyError, TypeError, ValueError, OverflowError):
        return None
