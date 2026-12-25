"""統一錯誤格式：{"error": {"code", "message", "details"?}}。未預期的例外只回 500 與追蹤編號，不回 stack trace。"""
import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger('tlm.api')


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details=None):
        self.status, self.code, self.message, self.details = status, code, message, details


def body(code, message, details=None):
    e = {'code': code, 'message': message}
    if details is not None:
        e['details'] = details
    return {'error': e}


def install(app: FastAPI):
    @app.exception_handler(ApiError)
    async def _api(_: Request, e: ApiError):
        return JSONResponse(body(e.code, e.message, e.details), status_code=e.status)

    @app.exception_handler(RequestValidationError)
    async def _val(_: Request, e: RequestValidationError):
        # 只回欄位位置與原因，不回傳使用者送來的原始值（避免把輸入原樣反射回去）
        det = [{'field': '.'.join(str(x) for x in err['loc'][1:]) or err['loc'][0], 'reason': err['msg']} for err in e.errors()]
        return JSONResponse(body('validation_error', '輸入格式不正確', det), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException):
        code = {404: 'not_found', 405: 'method_not_allowed'}.get(e.status_code, 'http_error')
        return JSONResponse(body(code, str(e.detail)), status_code=e.status_code)

    @app.exception_handler(Exception)
    async def _any(request: Request, e: Exception):
        ref = uuid.uuid4().hex[:12]
        log.exception('unhandled error ref=%s path=%s', ref, request.url.path)   # 日誌不記 header（含 token）與 body
        return JSONResponse(body('internal_error', f'系統錯誤，追蹤編號 {ref}'), status_code=500)
