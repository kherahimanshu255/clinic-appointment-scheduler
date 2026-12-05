from fastapi import Request, HTTPException, Depends
from sqlalchemy.orm import Session
from passlib.context import CryptContext
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from app.config import SECRET_KEY
from app.database import get_db
from app.models import User

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
serializer = URLSafeTimedSerializer(SECRET_KEY)
COOKIE_NAME = "clinic_session"

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def create_session_token(user_id: int) -> str:
    return serializer.dumps({"user_id": user_id})

def get_current_user_optional(request: Request, db: Session = Depends(get_db)) -> User | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        data = serializer.loads(token, max_age=60 * 60 * 24 * 7)  # 7 days
        return db.query(User).filter(User.id == data.get("user_id")).first()
    except (BadSignature, SignatureExpired):
        return None

def get_current_user(user: User | None = Depends(get_current_user_optional)) -> User:
    if not user:
        raise HTTPException(status_code=303, detail="Not authenticated", headers={"Location": "/login"})
    return user

def require_front_desk(user: User = Depends(get_current_user)) -> User:
    if user.role != "front_desk":
        raise HTTPException(status_code=403, detail="Access denied: Front-Desk role required.")
    return user