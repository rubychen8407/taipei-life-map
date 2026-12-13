"""臺北中古屋出價建議 API（taipei-life-map 的後端）。啟動：uvicorn app.main:app --reload，文件：/docs"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import config, errors, valuation
from .db import Base, engine
from .routers import evaluations, listings, users

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')


@asynccontextmanager
async def lifespan(_):
    Base.metadata.create_all(engine)
    valuation.load()          # 預先載入實價登錄與模型，第一個請求不用等
    yield


app = FastAPI(
    title='臺北中古屋出價建議 API',
    version='0.1.0',
    lifespan=lifespan,
    description='匯入自己的房源 → 用內政部實價登錄算出保守／合理／積極三段出價與房貸負擔。'
                '估價模型與 taipei-life-map 前端相同（scripts/build_realprice.py）。',
)
errors.install(app)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=['GET', 'POST'],
                   allow_headers=['Authorization', 'Content-Type'])


@app.middleware('http')
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['X-Frame-Options'] = 'DENY'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    if not request.url.path.startswith(('/docs', '/redoc', '/openapi')):
        resp.headers['Cache-Control'] = 'no-store'
    return resp


@app.get('/health', tags=['系統'])
def health():
    D = valuation.load()
    return {'status': 'ok', 'model_version': D.version, 'data_through': D.v['through'], 'sales': len(D.sales)}


app.include_router(users.router)
app.include_router(listings.router)
app.include_router(evaluations.router)
