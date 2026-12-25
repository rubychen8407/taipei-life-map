"""Bearer token 驗證。token 用 secrets 產生（256 bit），資料庫只存 SHA-256；比對用 hash 查表，不做字串比較。"""
import hashlib
import secrets

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .errors import ApiError
from .models import User


def new_token() -> str:
    return 'tlm_' + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.startswith('Bearer '):
        raise ApiError(401, 'unauthorized', '需要登入：請在 Authorization 標頭帶 Bearer token')
    token = authorization[7:].strip()
    user = db.scalar(select(User).where(User.token_hash == hash_token(token))) if token else None
    if not user:
        raise ApiError(401, 'unauthorized', 'token 無效')
    return user
