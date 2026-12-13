from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import config
from ..auth import current_user
from ..db import get_db
from ..errors import ApiError
from ..importer import js_num, rows_from_csv, safe_link, validate
from ..models import Listing, User
from ..schemas import ImportResult, ListingIn, ListingOut
from ..valuation import TYPES

router = APIRouter(prefix='/listings', tags=['房源'])


def out(l: Listing) -> ListingOut:
    d = {c: getattr(l, c) for c in ListingOut.model_fields if c != 'type'}
    return ListingOut(**d, type=TYPES[l.type])


def owned(db: Session, user: User, listing_id: int) -> Listing:
    """越權防護：一律用 (id, owner_id) 查。別人的房源和不存在的房源都回 404，不透露資料是否存在。"""
    l = db.scalar(select(Listing).where(Listing.id == listing_id, Listing.owner_id == user.id))
    if not l:
        raise ApiError(404, 'listing_not_found', '找不到這筆房源')
    return l


@router.post('', status_code=201, response_model=ListingOut, summary='新增一筆房源（JSON）')
def create_listing(body: ListingIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    link = None
    if body.link:
        link = safe_link(body.link.strip())
        if not link:
            raise ApiError(422, 'validation_error', '輸入格式不正確', [{'field': 'link', 'reason': '只接受 http(s) 連結'}])
    row = {'addr': body.address, 'lat': body.lat, 'lng': body.lon, 'type': body.type, 'price': body.ask_price,
           'ping': body.ping, 'age': body.age, 'floor': f'{body.floor}/{body.total_floors}', 'link': link}
    data, why = validate(row)
    if why:
        raise ApiError(422, 'invalid_listing', why)
    if db.scalar(select(Listing.id).where(Listing.owner_id == user.id, Listing.dedupe_key == data['dedupe_key'])):
        raise ApiError(409, 'duplicate_listing', '這筆房源已經匯入過（同連結，或同地址＋開價＋樓層）')
    l = Listing(owner_id=user.id, **data)
    db.add(l)
    try:
        db.commit()
    except IntegrityError:          # 兩個請求同時送進來時，由資料庫唯一鍵擋第二筆
        db.rollback()
        raise ApiError(409, 'duplicate_listing', '這筆房源已經匯入過')
    return out(l)


@router.post('/import', response_model=ImportResult, summary='匯入房源表（CSV／TSV，第一列是欄位名稱）',
             openapi_extra={'requestBody': {'content': {'text/csv': {'schema': {'type': 'string'}}}, 'required': True}})
async def import_listings(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    raw = await request.body()
    if len(raw) > config.MAX_IMPORT_BYTES:
        raise ApiError(413, 'file_too_large', f'檔案超過 {config.MAX_IMPORT_BYTES // 1000} KB')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ApiError(422, 'bad_encoding', '請用 UTF-8 編碼的 CSV')
    rows = rows_from_csv(text)
    if rows is None:
        raise ApiError(422, 'no_address_column', '找不到「地址」欄，請確認第一列是欄位名稱')
    if len(rows) > config.MAX_IMPORT_ROWS:
        raise ApiError(413, 'too_many_rows', f'一次最多 {config.MAX_IMPORT_ROWS} 列')
    seen = set(db.scalars(select(Listing.dedupe_key).where(Listing.owner_id == user.id)))
    added, dup, rejected = [], 0, []
    for n, row in rows:
        data, why = validate(row)
        if why:
            rejected.append({'row': n, 'reason': why}); continue
        if data['dedupe_key'] in seen:
            dup += 1; continue
        seen.add(data['dedupe_key'])
        l = Listing(owner_id=user.id, **data)
        db.add(l); added.append(l)
        if row.get('bad_link'):
            rejected.append({'row': n, 'reason': '連結不是 http(s)，已略過連結、房源仍匯入'})
    db.commit()            # 整批一個交易：中途出錯就全部不寫入
    return ImportResult(added=len(added), duplicates=dup, rejected=rejected, listing_ids=[l.id for l in added])


@router.get('', response_model=list[ListingOut], summary='列出我的房源')
def list_listings(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [out(l) for l in db.scalars(select(Listing).where(Listing.owner_id == user.id).order_by(Listing.id))]


@router.get('/{listing_id}', response_model=ListingOut, summary='查一筆房源')
def get_listing(listing_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return out(owned(db, user, listing_id))
