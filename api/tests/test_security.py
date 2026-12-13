"""資安：未登入、越權存取、SQL Injection、危險連結、錯誤訊息不外洩、token 只存雜湊。"""
from sqlalchemy import inspect, select, text

from app import valuation
from app.db import SessionLocal, engine
from app.models import Listing, User
from conftest import LISTING, make_user


def test_requires_token(client):
    assert client.get('/listings').status_code == 401
    assert client.get('/listings', headers={'Authorization': 'Bearer nope'}).status_code == 401
    assert client.get('/listings', headers={'Authorization': 'Basic abc'}).status_code == 401
    assert client.post('/listings/import', content=b'x').status_code == 401


def test_cannot_access_other_users_data(client):
    alice, bob = make_user(client, 'alice@example.com'), make_user(client, 'bob@example.com')
    lid = client.post('/listings', json=LISTING, headers=alice).json()['id']
    eid = client.post(f'/listings/{lid}/evaluations', json={}, headers=alice).json()['id']
    # Bob 猜 id：讀、列評估、新增評估、讀評估都當作不存在（404，不透露資料存在）
    for r in (client.get(f'/listings/{lid}', headers=bob), client.get(f'/listings/{lid}/evaluations', headers=bob),
              client.post(f'/listings/{lid}/evaluations', json={}, headers=bob), client.get(f'/evaluations/{eid}', headers=bob)):
        assert r.status_code == 404
    assert client.get(f'/listings/{lid}', headers=bob).json() == client.get('/listings/999999', headers=bob).json()
    assert client.get('/listings', headers=bob).json() == []
    # Bob 匯入同一筆不算重複（每個人的資料各自獨立）
    assert client.post('/listings', json=LISTING, headers=bob).status_code == 201


def test_sql_injection_is_stored_as_text(client):
    h = make_user(client)
    evil = "虛構路1號'); DROP TABLE listings;--"
    r = client.post('/listings', json={**LISTING, 'address': evil, 'link': None}, headers=h)
    assert r.status_code == 201 and r.json()['address'] == evil
    assert 'listings' in inspect(engine).get_table_names()
    with SessionLocal() as db:
        assert db.scalar(select(Listing.address)) == evil
    assert client.get("/listings/1%20OR%201=1", headers=h).status_code == 422      # 路徑參數必須是整數


def test_dangerous_links_rejected(client):
    h = make_user(client)
    for u in ('javascript:alert(1)', 'data:text/html,<script>alert(1)</script>', 'https://', 'ftp://example.com/a'):
        r = client.post('/listings', json={**LISTING, 'link': u}, headers=h)
        assert r.status_code == 422, u


def test_unexpected_error_hides_internals(client, monkeypatch):
    h = make_user(client)
    lid = client.post('/listings', json=LISTING, headers=h).json()['id']

    def boom(*a, **k):
        raise RuntimeError('secret path /home/app/db password=hunter2')
    monkeypatch.setattr(valuation, 'evaluate', boom)
    r = client.post(f'/listings/{lid}/evaluations', json={}, headers=h)
    assert r.status_code == 500 and r.json()['error']['code'] == 'internal_error'
    assert 'hunter2' not in r.text and 'Traceback' not in r.text and 'RuntimeError' not in r.text


def test_validation_error_does_not_echo_input(client):
    h = make_user(client)
    r = client.post('/listings', json={**LISTING, 'ping': '<script>alert(1)</script>'}, headers=h)
    assert r.status_code == 422 and '<script>' not in r.text


def test_token_stored_only_as_hash(client):
    r = client.post('/users', json={'email': 't@example.com'})
    token = r.json()['token']
    with SessionLocal() as db:
        row = db.execute(text('select token_hash from users')).scalar()
        assert token not in row and len(row) == 64
        assert db.scalar(select(User)).email == 't@example.com'


def test_security_headers(client):
    r = client.get('/health')
    assert r.headers['x-content-type-options'] == 'nosniff' and r.headers['x-frame-options'] == 'DENY'
    assert r.headers['cache-control'] == 'no-store'
