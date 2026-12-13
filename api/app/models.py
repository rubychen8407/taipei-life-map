"""資料模型：使用者 1—N 房源 1—N 評估。所有查詢都帶 owner_id，資料只屬於建立它的使用者。"""
from datetime import datetime, timezone

from sqlalchemy import JSON, Float, ForeignKey, Integer, String, DateTime, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)   # 只存 SHA-256，原始 token 只在建立時回傳一次
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Listing(Base):
    """使用者自己匯入的房源。dedupe_key 規則與 app 的 listingKey() 相同：有連結用第一個連結，否則 地址|開價|樓層。"""
    __tablename__ = 'listings'
    __table_args__ = (UniqueConstraint('owner_id', 'dedupe_key', name='uq_listing_owner_key'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    dedupe_key: Mapped[str] = mapped_column(String(600))
    address: Mapped[str] = mapped_column(String(200))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    district: Mapped[str] = mapped_column(String(10))
    type: Mapped[int] = mapped_column(Integer)            # 0 住宅大樓、1 華廈、2 公寓
    ping: Mapped[float] = mapped_column(Float)
    age: Mapped[int] = mapped_column(Integer)
    floor: Mapped[int] = mapped_column(Integer)
    total_floors: Mapped[int] = mapped_column(Integer)
    ask_price: Mapped[float | None] = mapped_column(Float, nullable=True)   # 萬，不含車位
    link: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    evaluations: Mapped[list['Evaluation']] = relationship(back_populates='listing', cascade='all, delete-orphan')


class Evaluation(Base):
    """一次出價評估的快照。同一房源、同一組輸入、同一版模型只存一筆（重複送出回傳原本那筆）。
    家庭月收入只用來當下計算負擔率，不寫進資料庫。"""
    __tablename__ = 'evaluations'
    __table_args__ = (UniqueConstraint('listing_id', 'input_hash', 'model_version', name='uq_eval_inputs'),
                      Index('ix_eval_owner', 'owner_id'))
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    listing_id: Mapped[int] = mapped_column(ForeignKey('listings.id', ondelete='CASCADE'))
    input_hash: Mapped[str] = mapped_column(String(64))
    model_version: Mapped[str] = mapped_column(String(20))   # valuation.json 的 built 日期
    inputs: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    listing: Mapped[Listing] = relationship(back_populates='evaluations')
