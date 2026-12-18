from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.errors import Forbidden, Unauthorized
from app.core.security import decode_token
from app.db.session import get_db
from app.models import User
from app.repositories import user_repo

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise Unauthorized()
    user = user_repo.get(db, decode_token(creds.credentials))
    if user is None:
        raise Unauthorized("Invalid or expired token")
    return user


def is_admin(user: User) -> bool:
    return bool(user.is_admin) or user.username in get_settings().admin_usernames


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not is_admin(user):
        raise Forbidden("Admin access required")
    return user
