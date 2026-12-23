"""Secure server-side authentication: scrypt passwords and opaque sessions.

No plaintext passwords or raw session tokens are stored in the database.
Passwords are salted and hashed with scrypt; session tokens are 256-bit random
values stored only as SHA-256 digests and delivered in HttpOnly cookies.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models import AuthSession, User

SESSION_COOKIE_NAME = "voice_splitter_session"
SESSION_TTL = timedelta(days=30)

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_MAXMEM = 64 * 1024 * 1024
_SCRYPT_DKLEN = 32


class AuthError(Exception):
    """Base authentication error."""


class EmailAlreadyRegisteredError(AuthError):
    """Signup attempted with an email that already has an account."""


class InvalidEmailError(AuthError):
    """Email failed basic validation/normalization."""


def normalize_email(value: str) -> str:
    if not isinstance(value, str):
        raise InvalidEmailError("invalid email address")
    email = value.strip().lower()
    if len(email) > 254 or not _EMAIL_PATTERN.fullmatch(email):
        raise InvalidEmailError("invalid email address")
    return email


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value.encode("ascii"))


def hash_password(password: str) -> str:
    if not isinstance(password, str) or not password:
        raise ValueError("password must not be empty")
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        maxmem=_SCRYPT_MAXMEM,
        dklen=_SCRYPT_DKLEN,
    )
    return (
        f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}"
        f"${_b64encode(salt)}${_b64encode(derived)}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    if not isinstance(password, str) or not password or not stored_hash:
        return False
    try:
        scheme, n_raw, r_raw, p_raw, salt_raw, expected_raw = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        n, r, p = int(n_raw), int(r_raw), int(p_raw)
        if not (2 <= n <= 2**20 and 1 <= r <= 32 and 1 <= p <= 16):
            return False
        salt = _b64decode(salt_raw)
        expected = _b64decode(expected_raw)
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            maxmem=_SCRYPT_MAXMEM,
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except (ValueError, TypeError):
        return False


# A valid scrypt hash used to equalize timing when an email does not exist.
_DUMMY_PASSWORD_HASH = hash_password("timing-equalizer-not-a-real-password")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def fallback_display_name(email: str) -> str:
    """Derive a readable display name for legacy accounts without a name."""
    local = email.strip().lower().split("@", 1)[0]
    local = re.sub(r"\d+$", "", local) or local
    parts = [part for part in re.split(r"[._-]+", local) if part]
    name = " ".join(part[:1].upper() + part[1:] for part in parts).strip()
    return (name or "User")[:80]


def clean_display_name(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError("name must not be empty")
    if len(cleaned) > 80:
        raise ValueError("name is too long (80 characters max)")
    return cleaned


def user_display_name(user: User) -> str:
    if user.name and user.name.strip():
        return user.name.strip()
    return fallback_display_name(user.email)


def mask_email(email: str) -> str:
    local, separator, domain = email.partition("@")
    if not separator or not local:
        return "***"
    return f"{local[:1]}***@{domain}"


def register_user(
    session: Session, *, email: str, password: str, name: str | None = None
) -> User:
    normalized = normalize_email(email)
    if session.scalar(select(User).where(User.email == normalized)) is not None:
        raise EmailAlreadyRegisteredError("an account with that email already exists")

    resolved_name = clean_display_name(name) or fallback_display_name(normalized)
    user = User(
        email=normalized,
        name=resolved_name,
        password_hash=hash_password(password),
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise EmailAlreadyRegisteredError("an account with that email already exists") from exc
    return user


def authenticate_user(session: Session, *, email: str, password: str) -> User | None:
    try:
        normalized = normalize_email(email)
    except InvalidEmailError:
        verify_password(password, _DUMMY_PASSWORD_HASH)
        return None

    user = session.scalar(select(User).where(User.email == normalized))
    if user is None:
        verify_password(password, _DUMMY_PASSWORD_HASH)
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_session(session: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    session.execute(delete(AuthSession).where(AuthSession.expires_at < now))
    session.add(
        AuthSession(
            token_hash=_token_hash(token),
            user_id=user.id,
            expires_at=now + SESSION_TTL,
        )
    )
    session.commit()
    return token


def resolve_session(session: Session, token: str | None) -> User | None:
    if not token:
        return None
    auth_session = session.scalar(
        select(AuthSession).where(AuthSession.token_hash == _token_hash(token))
    )
    if auth_session is None:
        return None
    if _as_utc(auth_session.expires_at) <= datetime.now(timezone.utc):
        session.delete(auth_session)
        session.commit()
        return None
    return session.get(User, auth_session.user_id)


def revoke_session(session: Session, token: str | None) -> None:
    if not token:
        return
    session.execute(
        delete(AuthSession).where(AuthSession.token_hash == _token_hash(token))
    )
    session.commit()
