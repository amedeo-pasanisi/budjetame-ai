from datetime import datetime, timedelta, timezone
import hashlib
import secrets

import bcrypt
import jwt

from sqlalchemy.orm import Session

from app.config import settings
from app.models import Account


# bcrypt reads the first 72 bytes of a password and, since 5.0, raises on a
# longer one instead of ignoring the rest.
MAX_PASSWORD_BYTES = 72


def hash_password(password: str) -> str:
    """Hash a plaintext password for storage (bcrypt)."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Return True when `password` matches the stored bcrypt hash. A
    password longer than bcrypt reads was never hashed, so it matches no
    hash: it is a wrong password like any other, not an error."""
    encoded = password.encode("utf-8")
    if len(encoded) > MAX_PASSWORD_BYTES:
        return False
    return bcrypt.checkpw(encoded, password_hash.encode("utf-8"))


def create_access_token(account: Account) -> str:
    """Issue a signed JWT for a session of `account`: its id as `sub` and
    the session epoch it is issued in as `epoch`."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(account.id),
        "epoch": account.session_epoch,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def account_for_token(session: Session, token: str) -> Account | None:
    """The Account a session token signs in, or None: the token is forged
    or expired, its Account is gone, or the Account has since signed its
    sessions out (`end_sessions`). A token issued before epochs existed
    carries none and reads as epoch 0."""
    try:
        payload = jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
    except jwt.PyJWTError:
        return None
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.isdigit():
        return None
    account = session.get(Account, int(sub))
    if account is None or payload.get("epoch", 0) != account.session_epoch:
        return None
    return account


def end_sessions(account: Account) -> None:
    """Sign out every open session of the Account: the tokens issued so far
    stop being accepted. The caller commits."""
    account.session_epoch += 1


def new_reset_token() -> str:
    """A fresh password-reset token for an email link (issue #83)."""
    return secrets.token_urlsafe(32)


def hash_reset_token(token: str) -> str:
    """The stored form of a reset token: only the sha256 is persisted, so a
    database leak cannot be replayed."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
