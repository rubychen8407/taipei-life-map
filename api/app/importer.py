"""房源匯入：欄位規則與 app 的 rowsToListings() 相同（第一個含「地址」的列是欄位名稱），但比 app 嚴格：
app 會猜缺的型態／樓層（預設 4/7 樓），API 為了不存進錯誤資料，缺或不合理就整列拒收並說明原因。
地址轉座標不在範圍內：沒有緯度／經度的列回報「找不到位置」（同 app 匯入結果的三類：新增／重複／找不到位置）。"""
import csv
import io
import re
from urllib.parse import urlparse

from .geo import district_of
from .valuation import TYPES

LCOL = {
    'addr': re.compile(r'地址|路段|門牌|address', re.I),
    'lat': re.compile(r'^(緯度|lat|latitude)$', re.I),
    'lng': re.compile(r'^(經度|lng|lon|long|longitude)$', re.I),
    'type': re.compile(r'型態|類型'),
    'price': re.compile(r'開價\(萬\)|開價（萬）|^開價$|總價'),
    'ping': re.compile(r'^建坪|^坪數'),
    'floor': re.compile(r'樓層'),
    'age': re.compile(r'屋齡'),
    'link': re.compile(r'^(連結|網址|url|link)$', re.I),
}
URL = re.compile(r'^https?://', re.I)
CTRL = re.compile(r'[\x00-\x1f\x7f]')


def _cell(v):
    return '' if v is None else str(v).lstrip("'").strip()


def _num(v):
    try:
        x = float(re.sub(r'[,%萬]', '', _cell(v)))
        return x if x == x and abs(x) != float('inf') else None
    except ValueError:
        return None


def type_index(s: str):
    """同 app listingForm()：完全相同、或互相包含（「大樓」對到「住宅大樓」）"""
    s = (s or '').strip()
    if not s:
        return None
    for i, n in enumerate(TYPES):
        if n == s or s in n or n.replace('住宅', '') in s:
            return i
    return None


def safe_link(u: str):
    """只收 http(s) 且有網域的連結；javascript:、data: 等一律不收，避免前端點開時執行程式（存放型 XSS）"""
    if not URL.match(u) or len(u) > 500:
        return None
    p = urlparse(u)
    return u if p.scheme in ('http', 'https') and p.netloc and not CTRL.search(u) else None


def js_num(x):
    return '' if x is None else (str(int(x)) if x == int(x) else repr(x))


def parse_rows(text: str):
    first = text.split('\n', 1)[0]
    delim = '\t' if first.count('\t') > first.count(',') else ','
    return [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(_cell(c) for c in r)]


def validate(row: dict):
    """row：{addr, lat, lng, type, price, ping, floor, age, link}；回傳 (房源欄位, None) 或 (None, 原因)"""
    addr = _cell(row.get('addr'))
    if not addr:
        return None, '缺地址'
    if len(addr) > 200 or CTRL.search(addr):
        return None, '地址過長或含控制字元'
    lat, lng = row.get('lat'), row.get('lng')
    if lat is None or lng is None:
        return None, '找不到位置：缺緯度／經度'
    if not (20 < lat < 30 and 118 < lng < 125):
        return None, '緯度／經度不在臺灣範圍'
    dist = district_of(lat, lng)
    if not dist:
        return None, '位置不在臺北市（估價模型只涵蓋臺北市）'
    t = type_index(row.get('type') or '')
    if t is None:
        return None, '型態需為住宅大樓／華廈／公寓'
    ping, age = row.get('ping'), row.get('age')
    if ping is None or not 5 <= ping <= 150:
        return None, '坪數需在 5～150'
    if age is None or not 1 <= round(age) <= 80:
        return None, '屋齡需在 1～80 年'
    fm = re.search(r'(-?\d+)\s*/\s*(\d+)', _cell(row.get('floor')))
    if not fm:
        return None, '樓層格式需為「所在樓層/總樓層」，例如 5/12'
    fl, tot = int(fm.group(1)), int(fm.group(2))
    if not 1 <= fl <= tot <= 80:
        return None, '樓層不合理（需 1 ≤ 所在樓層 ≤ 總樓層 ≤ 80）'
    price = row.get('price')
    if price is not None and not 100 <= price <= 100000:
        return None, '開價需在 100～100,000 萬'
    link = row.get('link')
    key = link or f"{addr}|{js_num(price)}|{_cell(row.get('floor'))}"   # 同 app listingKey()
    return {'dedupe_key': key, 'address': addr, 'lat': lat, 'lon': lng, 'district': dist, 'type': t, 'ping': ping,
            'age': round(age), 'floor': fl, 'total_floors': tot, 'ask_price': price, 'link': link}, None


def rows_from_csv(text: str):
    """回傳 (列號, row dict) 的清單；找不到「地址」欄回傳 None"""
    rows = parse_rows(text)
    hi = next((i for i, r in enumerate(rows) if any(LCOL['addr'].search(_cell(c)) for c in r)), -1)
    if hi < 0:
        return None
    H = [_cell(c) for c in rows[hi]]
    col = {}
    for k, rx in LCOL.items():
        for i, h in enumerate(H):
            if rx.search(h) and not (k == 'price' and re.search(r'單價|vs', h, re.I)):
                col[k] = i
                break
    out = []
    for n, r in enumerate(rows[hi + 1:], start=hi + 2):
        g = lambda k: r[col[k]] if k in col and col[k] < len(r) else None
        # 連結：有「連結」欄就看那一欄（不是 http(s) 就回報略過）；沒有就和 app 一樣取第一個 http(s) 儲存格
        lc = _cell(g('link'))
        links = [lc] if lc else [u for u in (_cell(c) for c in r) if URL.match(u)]
        out.append((n, {'addr': g('addr'), 'lat': _num(g('lat')), 'lng': _num(g('lng')), 'type': _cell(g('type')),
                        'price': _num(g('price')), 'ping': _num(g('ping')), 'floor': g('floor'), 'age': _num(g('age')),
                        'link': safe_link(links[0]) if links else None, 'bad_link': bool(links) and not safe_link(links[0])}))
    return out
