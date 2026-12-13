import hashlib
import json

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import valuation
from ..auth import current_user
from ..db import get_db
from ..errors import ApiError
from ..models import Evaluation, User
from ..schemas import EvaluationIn, EvaluationOut
from .listings import owned

router = APIRouter(tags=['出價評估'])
COND = {'move_in': 0, 'partial_reno': 1, 'full_reno': 2}


def _burden(result: dict, fin: dict):
    """負擔率當下算、不儲存（家庭月收入屬於敏感財務資訊）"""
    inc = fin.get('monthly_income')
    if not inc:
        return None
    return round((result['loan']['monthly_payment'] + (fin.get('management_fee') or 0)) / inc, 3)


def _out(e: Evaluation, created: bool, fin: dict) -> EvaluationOut:
    res = dict(e.result, loan=dict(e.result['loan'], burden_ratio=_burden(e.result, fin)))
    return EvaluationOut(id=e.id, listing_id=e.listing_id, created=created, inputs=e.inputs, result=res, created_at=e.created_at)


@router.post('/listings/{listing_id}/evaluations', response_model=EvaluationOut, status_code=201,
             summary='對一筆房源算出價建議（保守／合理／積極）與房貸負擔',
             responses={200: {'description': '同一組輸入已評估過，回傳原本那筆（不重複建立）'},
                        404: {'description': '房源不存在或不是你的'},
                        422: {'description': '輸入錯誤，或附近可比成交不足 10 筆（不給出價）'}})
def create_evaluation(listing_id: int, body: EvaluationIn, response: Response,
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    listing = owned(db, user, listing_id)
    fin = body.finance.model_dump()
    stored_fin = {k: v for k, v in fin.items() if k != 'monthly_income'}
    inputs = {'condition': body.condition, 'reno_budget': body.reno_budget, 'finance': stored_fin,
              'listing': {k: getattr(listing, k) for k in ('type', 'ping', 'age', 'floor', 'total_floors', 'ask_price', 'lat', 'lon')}}
    version = valuation.load().version
    h = hashlib.sha256(json.dumps(inputs, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    existing = db.scalar(select(Evaluation).where(Evaluation.listing_id == listing.id, Evaluation.input_hash == h,
                                                  Evaluation.model_version == version))
    if existing:
        response.status_code = 200
        return _out(existing, False, fin)

    try:
        result = valuation.evaluate(listing, COND[body.condition], body.reno_budget, fin)
    except valuation.InsufficientComps as e:
        raise ApiError(422, 'insufficient_comparables',
                       f'附近 1.2 公里內同類型的可比成交只有 {e.n} 筆（至少要 {e.need} 筆），資料不足不提供出價',
                       {'comparables': e.n, 'required': e.need})
    result['loan'].pop('burden_ratio', None)
    ev = Evaluation(owner_id=user.id, listing_id=listing.id, input_hash=h, model_version=version, inputs=inputs, result=result)
    db.add(ev)
    try:
        db.commit()
    except IntegrityError:          # 同時送出兩次：唯一鍵擋下第二筆，回傳第一筆
        db.rollback()
        response.status_code = 200
        return _out(db.scalar(select(Evaluation).where(Evaluation.listing_id == listing.id, Evaluation.input_hash == h,
                                                       Evaluation.model_version == version)), False, fin)
    return _out(ev, True, fin)


@router.get('/listings/{listing_id}/evaluations', response_model=list[EvaluationOut], summary='這筆房源的評估紀錄')
def list_evaluations(listing_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    listing = owned(db, user, listing_id)
    return [_out(e, False, {}) for e in db.scalars(select(Evaluation).where(Evaluation.listing_id == listing.id).order_by(Evaluation.id))]


@router.get('/evaluations/{evaluation_id}', response_model=EvaluationOut, summary='查一筆評估')
def get_evaluation(evaluation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    e = db.scalar(select(Evaluation).where(Evaluation.id == evaluation_id, Evaluation.owner_id == user.id))
    if not e:
        raise ApiError(404, 'evaluation_not_found', '找不到這筆評估')
    return _out(e, False, {})
