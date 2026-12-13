"""失敗情境：格式錯誤、重複操作、資料不足、檔案過大。每一種都要回清楚的錯誤碼，而且不寫入錯誤資料。"""
from app import config
from conftest import LISTING, import_sample, make_user


def err(r):
    return r.json()['error']['code']


def test_validation_errors_are_422_and_not_saved(client):
    h = make_user(client)
    for bad in ({**LISTING, 'ping': -3}, {**LISTING, 'type': '別墅'}, {**LISTING, 'lat': 'abc'},
                {**LISTING, 'admin': True}, {k: v for k, v in LISTING.items() if k != 'address'}):
        r = client.post('/listings', json=bad, headers=h)
        assert r.status_code == 422 and err(r) == 'validation_error', bad
        assert r.json()['error']['details'][0]['field']
    assert client.get('/listings', headers=h).json() == []


def test_business_validation(client):
    h = make_user(client)
    r = client.post('/listings', json={**LISTING, 'floor': 9, 'total_floors': 7}, headers=h)
    assert r.status_code == 422 and err(r) == 'invalid_listing'
    r = client.post('/listings', json={**LISTING, 'lat': 25.012, 'lon': 121.463}, headers=h)   # 新北市
    assert r.status_code == 422 and '不在臺北市' in r.json()['error']['message']


def test_duplicate_listing_is_409(client):
    h = make_user(client)
    assert client.post('/listings', json=LISTING, headers=h).status_code == 201
    r = client.post('/listings', json=LISTING, headers=h)
    assert r.status_code == 409 and err(r) == 'duplicate_listing'
    nolink = {**LISTING, 'link': None, 'address': '虛構測試路2號'}
    assert client.post('/listings', json=nolink, headers=h).status_code == 201
    assert client.post('/listings', json=nolink, headers=h).status_code == 409      # 沒連結：地址＋開價＋樓層相同
    assert len(client.get('/listings', headers=h).json()) == 2


def test_duplicate_email_is_409(client):
    make_user(client, 'x@example.com')
    r = client.post('/users', json={'email': 'X@example.com'})
    assert r.status_code == 409 and err(r) == 'email_taken'


def test_insufficient_comparables_gives_no_offer(client):
    h = make_user(client)
    j = import_sample(client, h)
    mountain = next(l for l in client.get('/listings', headers=h).json() if l['address'] == '虛構山區示範路9號')
    r = client.post(f"/listings/{mountain['id']}/evaluations", json={}, headers=h)
    assert r.status_code == 422 and err(r) == 'insufficient_comparables'
    assert r.json()['error']['details']['comparables'] < 10
    assert client.get(f"/listings/{mountain['id']}/evaluations", headers=h).json() == []
    assert j['added'] == 6


def test_import_without_address_column(client):
    h = make_user(client)
    r = client.post('/listings/import', content='名稱,價格\nA,100\n'.encode(), headers={**h, 'Content-Type': 'text/csv'})
    assert r.status_code == 422 and err(r) == 'no_address_column'


def test_import_too_large(client):
    h = make_user(client)
    big = b'\xe5\x9c\xb0\xe5\x9d\x80\n' + b'x' * (config.MAX_IMPORT_BYTES + 10)
    r = client.post('/listings/import', content=big, headers={**h, 'Content-Type': 'text/csv'})
    assert r.status_code == 413 and err(r) == 'file_too_large'


def test_import_too_many_rows(client):
    h = make_user(client)
    rows = '地址,緯度,經度,型態,開價(萬),坪數,樓層,屋齡\n' + ''.join(
        f'虛構路{i}號,25.05,121.55,華廈,2000,30,3/7,20\n' for i in range(config.MAX_IMPORT_ROWS + 1))
    r = client.post('/listings/import', content=rows.encode(), headers={**h, 'Content-Type': 'text/csv'})
    assert r.status_code == 413 and err(r) == 'too_many_rows'
    assert client.get('/listings', headers=h).json() == []


def test_import_bad_encoding(client):
    h = make_user(client)
    r = client.post('/listings/import', content='地址,緯度\n台北,25'.encode('big5'), headers={**h, 'Content-Type': 'text/csv'})
    assert r.status_code == 422 and err(r) == 'bad_encoding'


def test_bad_evaluation_input(client):
    h = make_user(client)
    lid = client.post('/listings', json=LISTING, headers=h).json()['id']
    for bad in ({'condition': 'demolish'}, {'reno_budget': -1}, {'finance': {'rate': 99}}, {'finance': {'years': 0}}):
        r = client.post(f'/listings/{lid}/evaluations', json=bad, headers=h)
        assert r.status_code == 422, bad
    assert client.get(f'/listings/{lid}/evaluations', headers=h).json() == []
