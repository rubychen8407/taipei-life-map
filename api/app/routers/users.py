from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import hash_token, new_token
from ..db import get_db
from ..errors import ApiError
from ..models import User
from ..schemas import UserCreate, UserCreated

router = APIRouter(prefix='/users', tags=['使用者'])


@router.post('', status_code=201, response_model=UserCreated, summary='建立使用者並取得 API token（只顯示一次）')
def create_user(body: UserCreate, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise ApiError(409, 'email_taken', '這個 email 已經註冊過')
    token = new_token()
    u = User(email=email, token_hash=hash_token(token))
    db.add(u); db.commit()
    return UserCreated(id=u.id, email=u.email, token=token)
