from fastapi import APIRouter, Depends
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import Conflict, Unauthorized
from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.repositories import user_repo
from app.schemas.auth import Credentials, TokenResponse

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_for(user) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user.id), user_id=user.id, username=user.username
    )


@router.post("/signup", response_model=TokenResponse)
def signup(body: Credentials, db: Session = Depends(get_db)):
    try:
        user = user_repo.create_user(db, body.username, hash_password(body.password))
    except IntegrityError:
        db.rollback()
        raise Conflict("Username already exists")
    return _token_for(user)


@router.post("/login", response_model=TokenResponse)
def login(body: Credentials, db: Session = Depends(get_db)):
    user = user_repo.get_by_username(db, body.username)
    # Same error for unknown user and wrong password: don't reveal which usernames exist.
    if not user or not verify_password(body.password, user.password):
        raise Unauthorized("Invalid credentials")
    return _token_for(user)
