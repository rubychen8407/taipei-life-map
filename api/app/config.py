"""設定：只從環境變數讀，程式碼裡沒有任何秘密。"""
import os
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
REPO = API_DIR.parent                      # taipei-life-map 根目錄：data/、config/、scripts/

DATABASE_URL = os.environ.get('TLM_DATABASE_URL', f"sqlite:///{API_DIR / 'tlm_api.db'}")
DATA_DIR = Path(os.environ.get('TLM_DATA_DIR', REPO / 'data'))
FINANCE_JSON = Path(os.environ.get('TLM_FINANCE_JSON', REPO / 'config' / 'finance.json'))
DISTRICTS_GEOJSON = REPO / 'taipei_districts.geojson'

MAX_IMPORT_BYTES = 1_000_000               # 匯入檔上限 1 MB
MAX_IMPORT_ROWS = 500                      # 一次最多 500 列
CORS_ORIGINS = [o for o in os.environ.get('TLM_CORS_ORIGINS', 'https://rubychen8407.github.io').split(',') if o]
