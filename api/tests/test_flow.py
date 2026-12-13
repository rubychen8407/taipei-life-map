"""正常流程：建立使用者 → 匯入房源 → 出價評估 → 查詢結果；重複送出不會產生重複資料。"""
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Evaluation, Listing
from conftest import LISTING, import_sample, make_user


def test_health(client):
    j = client.get('/health').json()
    assert j['status'] == 'ok' and j['sales'] > 1000


def test_import_reports_added_duplicates_rejected(client):
    h = make_user(client)
    j = import_sample(client, h)
    assert j['added'] == 6 and j['duplicates'] == 1
    reasons = {r['row']: r['reason'] for r in j['rejected']}
    assert reasons[7].startswith('找不到位置')
    assert '不在臺北市' in reasons[8]
    assert '樓層不合理' in reasons[9]
    assert '連結不是 http(s)' in reasons[10]              # 危險連結：房源匯入、連結略過
    listings = client.get('/listings', headers=h).json()
    assert len(listings) == 6
    danger = next(l for l in listings if l['address'] == '虛構示範路八段8號')
    assert danger['link'] is None
    assert {l['district'] for l in listings} >= {'松山區', '內湖區', '大安區', '南港區'}


def test_reimport_is_all_duplicates(client):
    h = make_user(client)
    import_sample(client, h)
    j = import_sample(client, h)
    assert j['added'] == 0 and j['duplicates'] == 7


def test_evaluation_business_rules(client):
    h = make_user(client)
    lid = client.post('/listings', json=LISTING, headers=h).json()['id']
    r = client.post(f'/listings/{lid}/evaluations', json={'finance': {'monthly_income': 180000}}, headers=h)
    assert r.status_code == 201, r.text
    j = r.json()
    o = j['result']['offer']
    assert j['created'] is True
    assert o['conservative'] <= o['reasonable'] <= o['aggressive'] <= LISTING['ask_price']   # 三段遞增、不超過開價
    assert j['result']['comparables']['n'] >= 10
    ln = j['result']['loan']
    assert ln['price'] == o['reasonable'] and abs(ln['loan'] - 0.8 * ln['price']) < 0.11      # 預設 8 成
    assert ln['stress_payment_plus_1pct'] > ln['monthly_payment']
    assert ln['burden_ratio'] == round(ln['monthly_payment'] / 180000, 3)
    got = client.get(f"/evaluations/{j['id']}", headers=h).json()
    assert got['result']['offer'] == o


def test_renovation_lowers_offer(client):
    h = make_user(client)
    lid = client.post('/listings', json={**LISTING, 'ask_price': None}, headers=h).json()['id']
    a = client.post(f'/listings/{lid}/evaluations', json={}, headers=h).json()['result']['offer']
    b = client.post(f'/listings/{lid}/evaluations', json={'condition': 'full_reno', 'reno_budget': 200}, headers=h).json()['result']['offer']
    assert abs((a['reasonable'] - b['reasonable']) - 0.6 * 200) < 0.2                         # 全室翻修扣 60% 裝潢預算


def test_same_request_twice_is_idempotent(client):
    h = make_user(client)
    lid = client.post('/listings', json=LISTING, headers=h).json()['id']
    body = {'condition': 'partial_reno', 'reno_budget': 100}
    r1 = client.post(f'/listings/{lid}/evaluations', json=body, headers=h)
    r2 = client.post(f'/listings/{lid}/evaluations', json=body, headers=h)
    assert (r1.status_code, r2.status_code) == (201, 200)
    assert r1.json()['id'] == r2.json()['id'] and r2.json()['created'] is False
    assert len(client.get(f'/listings/{lid}/evaluations', headers=h).json()) == 1


def test_income_is_never_stored(client):
    h = make_user(client)
    lid = client.post('/listings', json=LISTING, headers=h).json()['id']
    client.post(f'/listings/{lid}/evaluations', json={'finance': {'monthly_income': 123457}}, headers=h)
    with SessionLocal() as db:
        ev = db.scalar(select(Evaluation))
        dump = str(ev.inputs) + str(ev.result)
    assert '123457' not in dump and 'monthly_income' not in dump and 'burden_ratio' not in str(ev.result['loan'])
    # 之後查詢沒有收入，就不顯示負擔率
    assert client.get(f'/evaluations/{ev.id}', headers=h).json()['result']['loan']['burden_ratio'] is None


def test_listing_rows_belong_to_owner(client):
    h = make_user(client)
    import_sample(client, h)
    with SessionLocal() as db:
        assert {l.owner_id for l in db.scalars(select(Listing))} == {1}
