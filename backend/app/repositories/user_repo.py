from sqlalchemy.orm import Session

from app.models import User


def create_user(db: Session, username: str, password_hash: str) -> User:
    user = User(username=username, password=password_hash)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def get_by_username(db: Session, username: str) -> User | None:
    return db.query(User).filter(User.username == username).first()


def get(db: Session, user_id: int) -> User | None:
    return db.get(User, user_id)
