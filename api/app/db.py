from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import config


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    kw = {'connect_args': {'check_same_thread': False}} if url.startswith('sqlite') else {}
    eng = create_engine(url, **kw)
    if url.startswith('sqlite'):
        @event.listens_for(eng, 'connect')
        def _fk(conn, _):          # SQLite 預設不檢查外鍵，要自己打開
            conn.execute('PRAGMA foreign_keys=ON')
    return eng


engine = make_engine(config.DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
