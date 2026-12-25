import os
import sys
import tempfile
from pathlib import Path

import pytest

_DB = Path(tempfile.mkdtemp()) / 'test.db'
os.environ['TLM_DATABASE_URL'] = f'sqlite:///{_DB}'          # 測試用獨立資料庫，在 import app 之前設定
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

SAMPLE = (Path(__file__).resolve().parent.parent / 'sample' / 'listings_demo.csv').read_bytes()
LISTING = {'address': '虛構測試路1號', 'lat': 25.0585, 'lon': 121.5601, 'type': '華廈', 'ping': 32.5, 'age': 38,
           'floor': 4, 'total_floors': 7, 'ask_price': 3280, 'link': 'https://example.com/listing/t-1'}


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def make_user(client, email='a@example.com'):
    r = client.post('/users', json={'email': email})
    assert r.status_code == 201, r.text
    return {'Authorization': 'Bearer ' + r.json()['token']}


def import_sample(client, h):
    r = client.post('/listings/import', content=SAMPLE, headers={**h, 'Content-Type': 'text/csv'})
    assert r.status_code == 200, r.text
    return r.json()
