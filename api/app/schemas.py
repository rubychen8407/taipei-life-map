from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

TypeName = Literal['住宅大樓', '華廈', '公寓']


class UserCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(min_length=3, max_length=254, pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


class UserCreated(BaseModel):
    id: int
    email: str
    token: str = Field(description='只會出現這一次，請自行保存；伺服器只存雜湊值')


class ListingIn(BaseModel):
    """單筆新增（JSON）。批次請用 POST /listings/import 上傳 CSV。"""
    model_config = ConfigDict(extra='forbid')
    address: str = Field(min_length=1, max_length=200)
    lat: float = Field(gt=20, lt=30)
    lon: float = Field(gt=118, lt=125)
    type: TypeName
    ping: float = Field(ge=5, le=150, description='坪數（不含車位）')
    age: int = Field(ge=1, le=80, description='屋齡（年）')
    floor: int = Field(ge=1, le=80)
    total_floors: int = Field(ge=1, le=80)
    ask_price: float | None = Field(default=None, ge=100, le=100000, description='開價（萬，不含車位）')
    link: str | None = Field(default=None, max_length=500)


class ListingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    address: str
    lat: float
    lon: float
    district: str
    type: str
    ping: float
    age: int
    floor: int
    total_floors: int
    ask_price: float | None
    link: str | None
    created_at: datetime


class ImportResult(BaseModel):
    added: int
    duplicates: int
    rejected: list[dict]
    listing_ids: list[int]


class FinanceIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    down_payment: float | None = Field(default=None, ge=0, le=100000, description='自備款（萬）；不填用 1 − 成數')
    years: int | None = Field(default=None, ge=1, le=40)
    rate: float | None = Field(default=None, ge=0, le=20, description='年利率（%）；不填用 config/finance.json')
    monthly_income: float | None = Field(default=None, gt=0, le=10_000_000, description='家庭月收入（元）；只用來算負擔率，不會儲存')
    management_fee: float | None = Field(default=None, ge=0, le=200_000)


class EvaluationIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    condition: Literal['move_in', 'partial_reno', 'full_reno'] = 'move_in'
    reno_budget: float = Field(default=0, ge=0, le=10000, description='裝潢預算（萬）')
    finance: FinanceIn = FinanceIn()

    @field_validator('reno_budget')
    @classmethod
    def _r(cls, v):
        return float(v)


class EvaluationOut(BaseModel):
    id: int
    listing_id: int
    created: bool = Field(description='false＝同一組輸入已評估過，回傳原本那筆')
    inputs: dict
    result: dict
    created_at: datetime
