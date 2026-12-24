from datetime import datetime, timedelta, timezone
import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import Any, Dict, Optional
import urllib.parse
import uuid
import jwt
from cryptography.fernet import Fernet
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import get_settings

settings = get_settings()

# SEC-001: Argon2id (memory_cost=65536 KiB, time_cost=3, parallelism=4)
_ph = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1) if settings.ENVIRONMENT == "test" else PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


# Offline list of very common passwords (base words); FR-AUTH-002 breached-password check.
_COMMON = ("password", "qwerty", "letmein", "welcome", "iloveyou", "admin123", "abc123", "123456", "monkey", "dragon", "cambodia", "phnompenh")


def validate_password_strength(password: str, username: str = "") -> Optional[str]:
    """FR-AUTH-002: at least 12 characters, mixed classes, not a common password."""
    if len(password) < 12:
        return "Password must be at least 12 characters long."
    if not any(c.isupper() for c in password):
        return "Password must contain at least one uppercase letter."
    if not any(c.islower() for c in password):
        return "Password must contain at least one lowercase letter."
    if not any(c.isdigit() for c in password):
        return "Password must contain at least one digit."
    if not any(not c.isalnum() for c in password):
        return "Password must contain at least one special character."
    low = password.lower()
    if any(w in low for w in _COMMON):
        return "Password contains a commonly used password. Choose another one."
    if len(username) >= 4 and username.lower() in low:
        return "Password must not contain the username."
    return None


def _token(payload: Dict[str, Any], expires: timedelta) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {**payload, "jti": str(uuid.uuid4()), "iat": int(now.timestamp()), "exp": int((now + expires).timestamp())},
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def create_access_token(subject: str, session_id: str) -> str:
    """Permissions are read from the database on every request, never from the token."""
    return _token({"sub": subject, "sid": session_id, "type": "access"}, timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))


def create_download_token(version_id: str, user_id: str) -> str:
    """FR-DOC-005: signed link, valid for 5 minutes."""
    return _token({"sub": user_id, "ver": version_id, "type": "download"}, timedelta(minutes=5))


def decode_token(token: str) -> Dict[str, Any]:
    return jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])


def new_opaque_token() -> tuple[str, str]:
    """(token for the client, SHA-256 hash for the database)."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_opaque_token(raw)


def hash_opaque_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


# --------------------------------------------------------------- field encryption (BR-SEC-004)
_fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"enc:" + settings.FIELD_ENCRYPTION_KEY.encode()).digest()))
_hash_key = hashlib.sha256(b"idx:" + settings.FIELD_ENCRYPTION_KEY.encode()).digest()


def encrypt_bytes(data: bytes) -> bytes:
    return _fernet.encrypt(data)


def decrypt_bytes(data: bytes) -> bytes:
    return _fernet.decrypt(data)


def encrypt_text(value: str) -> str:
    return _fernet.encrypt(value.encode()).decode()


def decrypt_text(value: str) -> str:
    return _fernet.decrypt(value.encode()).decode()


def blind_index(value: str) -> str:
    """Keyed hash used to find equal values without storing them."""
    return hmac.new(_hash_key, "".join(c for c in value.upper() if c.isalnum()).encode(), hashlib.sha256).hexdigest()


def mask_number(value: str) -> str:
    clean = value.strip()
    return "•" * max(len(clean) - 3, 3) + (clean[-3:] if len(clean) > 5 else "")


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def generate_totp_code(secret: str, for_time: Optional[int] = None, step: int = 30) -> str:
    padded = secret.strip().upper()
    padded += "=" * ((8 - len(padded) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    counter = (for_time if for_time is not None else int(time.time())) // step
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{code_int % 1000000:06d}"


def verify_totp_code(secret: str, code: str, skew: int = 1) -> bool:
    clean = code.strip().replace(" ", "")
    if not secret or not clean.isdigit() or len(clean) != 6:
        return False
    now = int(time.time())
    for delta in range(-skew, skew + 1):
        if hmac.compare_digest(generate_totp_code(secret, now + delta * 30), clean):
            return True
    return False


def build_totp_uri(username: str, secret: str, issuer: str = "ERMS") -> str:
    label = urllib.parse.quote(f"{issuer}:{username}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={urllib.parse.quote(issuer)}&digits=6&period=30"
