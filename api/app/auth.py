from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
import bcrypt
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import Device, User

bearer = HTTPBearer(auto_error=False)
settings = get_settings()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int, role: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(hours=settings.jwt_expire_hours)
    payload = {"sub": str(user_id), "role": role, "exp": expire}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def parse_venue_ids(raw: Optional[str]) -> list[int]:
    if not raw:
        return []
    out: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            out.append(int(part))
    return out


def serialize_venue_ids(ids: list[int]) -> Optional[str]:
    if not ids:
        return None
    return ",".join(str(i) for i in ids)


def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if not creds:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        payload = jwt.decode(creds.credentials, settings.jwt_secret, algorithms=["HS256"])
        user_id = int(payload.get("sub", 0))
    except (JWTError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = db.get(User, user_id)
    if not user or not user.active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive")
    return user


def get_user_from_bearer_or_query(
    access_token: Optional[str] = None,
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    """Allows <img src="...?access_token=JWT"> without Authorization header."""
    raw = (creds.credentials if creds else None) or access_token
    if not raw:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        payload = jwt.decode(raw, settings.jwt_secret, algorithms=["HS256"])
        user_id = int(payload.get("sub", 0))
    except (JWTError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = db.get(User, user_id)
    if not user or not user.active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive")
    return user


def require_roles(*roles: str):
    def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles and user.role != "superadmin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
        return user

    return _dep


def is_global_admin(user: User) -> bool:
    """Superadmin, or admin not linked to any venue."""
    if user.role == "superadmin":
        return True
    return user.role == "admin" and not parse_venue_ids(user.venue_ids)


def managed_venue_ids(user: User) -> Optional[set[int]]:
    """Venues an admin manages: None = all (global admin); empty set = none (not an admin)."""
    if is_global_admin(user):
        return None
    if user.role == "admin":
        return set(parse_venue_ids(user.venue_ids))
    return set()


def user_can_manage_venue(user: User, venue_id: Optional[int]) -> bool:
    scope = managed_venue_ids(user)
    if scope is None:
        return True
    return venue_id is not None and venue_id in scope


def require_global_admin(user: User = Depends(get_current_user)) -> User:
    if not is_global_admin(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Apenas admin geral")
    return user


def user_can_access_venue(user: User, venue_id: int) -> bool:
    if is_global_admin(user):
        return True
    if user.role == "player":
        return False
    return venue_id in parse_venue_ids(user.venue_ids)


def user_can_view_venue(user: User, venue_id: int) -> bool:
    """Read-only access (venues list, clips history). Players can browse every venue."""
    if user.role == "player":
        return True
    return user_can_access_venue(user, venue_id)


def get_device_by_token(
    x_device_token: Optional[str] = Header(default=None, alias="X-Device-Token"),
    db: Session = Depends(get_db),
) -> Optional[Device]:
    """Returns the device when the token matches an active device, else None."""
    import hashlib

    raw = (x_device_token or "").strip()
    if not raw:
        return None
    token_hash = hashlib.sha256(raw.encode()).hexdigest()
    return db.query(Device).filter(Device.token_hash == token_hash, Device.active.is_(True)).first()


def require_device_token(
    x_device_token: Optional[str] = Header(default=None, alias="X-Device-Token"),
    db: Session = Depends(get_db),
) -> Device:
    """Like get_device_by_token, but raises a clear 401 when missing/invalid."""
    import hashlib

    raw = (x_device_token or "").strip()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="X-Device-Token ausente",
        )
    token_hash = hashlib.sha256(raw.encode()).hexdigest()
    device = db.query(Device).filter(Device.token_hash == token_hash, Device.active.is_(True)).first()
    if not device:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="X-Device-Token inválido ou revogado — gere um novo token em Quadras → câmera → botões",
        )
    return device


def require_internal_token(
    x_internal_token: Optional[str] = Header(default=None, alias="X-Internal-Token"),
) -> None:
    if x_internal_token != settings.media_internal_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal token")
