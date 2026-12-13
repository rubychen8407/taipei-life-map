"""出價建議：直接重用 scripts/build_realprice.py 的模型函式（base_x、similarity、wquantile、dist_m），
讀 GitHub Actions 每月建好的 data/realprice.json、data/valuation.json、config/finance.json。
計算流程與 index.html 的 estimate() → marketH() → valOffers() → valLoan() 相同（一般房貸），
tests/test_consistency.py 會把兩邊的結果對照。"""
import json
import math
import sys
from dataclasses import dataclass
from functools import lru_cache

from . import config

sys.path.insert(0, str(config.REPO / 'scripts'))
import build_realprice as RP   # noqa: E402  重用，不複製

TYPES = ['住宅大樓', '華廈', '公寓']


class InsufficientComps(Exception):
    def __init__(self, n, need):
        self.n, self.need = n, need


@dataclass
class Data:
    sales: list
    v: dict
    fin: dict
    poi_pts: dict           # 每類設施所有點（中心＋面的頂點）

    @property
    def version(self):
        return self.v['built']


@lru_cache(maxsize=1)
def load() -> Data:
    rp = json.load(open(config.DATA_DIR / 'realprice.json', encoding='utf-8'))
    v = json.load(open(config.DATA_DIR / 'valuation.json', encoding='utf-8'))
    fin = json.load(open(config.FINANCE_JSON, encoding='utf-8'))
    city = json.load(open(config.DATA_DIR / 'city.json', encoding='utf-8'))['layers']
    sales = [{'pt': (a[0], a[1]), 'ym': a[2], 'dist': rp['districts'][a[3]], 't': a[4], 'ping': a[5], 'age': a[6],
              'fl': a[7], 'tot': a[8], 'up': a[9], 's': a[10], 'e': a[11]} for a in rp['sales']]
    pts = {lid: [p for f in city.get(lid, []) for p in [f['c']] + [q for ring in f.get('p') or [] for q in ring]]
           for lid in v['poi_layers']}
    return Data(sales, v, fin, pts)


def poi_score(D: Data, pt) -> float:
    """與 index.html poiScore() 相同：每類最近設施的步行分鐘（直線 ×1.25、每分鐘 80 公尺），10 分內 1 分、20 分 0 分，取平均"""
    tot = 0.0
    for lid in D.v['poi_layers']:
        d = min((RP.dist_m(pt, p) for p in D.poi_pts[lid]), default=1e9)
        tot += max(0.0, min(1.0, (20 - d * 1.25 / 80) / 10))
    return tot / len(D.v['poi_layers'])


def estimate(D: Data, sub: dict) -> dict:
    """與 index.html estimate() 相同：模型單價 × exp(最相似 25 筆可比案例殘差的距離加權分位數)"""
    v, C = D.v, D.v['comps']
    max_r, sb = C['radii'][-1], C['size_band']
    cand = []
    for r in D.sales:
        if r['t'] != sub['t'] or abs(r['age'] - sub['age']) > C['age_band'] or v['now_ym'] - r['ym'] >= C['months']:
            continue
        k = r['ping'] / sub['ping']
        if not sb[0] <= k <= sb[1]:
            continue
        d = RP.dist_m(sub['pt'], r['pt'])
        if d <= max_r:
            cand.append((d, r, RP.similarity(sub, r, d)))
    cand.sort(key=lambda x: x[2])
    comps = cand[:C['min'][0]]
    m = v['model']
    base = math.exp(sum(b * x for b, x in zip(m['b'], RP.base_x(sub))) + m['dist'].get(sub['dist'], 0.0) + m['now'])
    res = [x[1]['e'] for x in comps]
    ws = [1 / (1 + (x[0] / C['w_scale']) ** 2) for x in comps]
    poi = 0.0
    if comps:
        sbar = sum(x[1]['s'] for x in comps) / len(comps)
        poi = max(-0.08, min(0.08, math.exp(m['b'][v['feats'].index('poi')] * (sub['s'] - sbar)) - 1))
    return {'ok': len(comps) >= C['min'][1], 'n': len(comps), 'need': C['min'][1],
            'radius': round(max(x[0] for x in comps)) if comps else max_r, 'base': base, 'poi': poi,
            'q': lambda q: base * math.exp(RP.wquantile(res, ws, q))}


def market_h(D: Data, dist: str, t: int) -> dict:
    """與 index.html marketH() 相同：交易量、價格動能、議價率變化各自限制在 ±1 後平均；−1 買方 ～ +1 賣方"""
    mk, cl = D.v['market'], (lambda x: max(-1.0, min(1.0, x)))
    seg = mk.get(f'{dist}|{t}')
    md = mk.get(dist) or mk['全市']
    parts = {}
    m = seg if seg and seg.get('vol_z') is not None else md
    if m.get('vol_z') is not None:
        parts['volume'] = cl(m['vol_z'] / 2)
    elif m.get('vol_yoy') is not None:
        parts['volume'] = cl(m['vol_yoy'] / 0.3)
    m = seg if seg and seg.get('price_mom_local') else md
    if m.get('price_mom') is not None:
        parts['momentum'] = cl(m['price_mom'] / 0.05)
    b = D.fin.get('bargain_rate')
    if b and b.get('prev') is not None:
        parts['bargain'] = -cl((b['value'] - b['prev']) / 0.03)
    H = sum(parts.values()) / len(parts) if parts else 0.0
    return {'h': H, 'parts': parts, 'label': '買方市場' if H <= -0.3 else '賣方市場' if H >= 0.3 else '平衡市場'}


def offers(D: Data, est: dict, H: float, ping: float, ask: float | None, cond: int, reno: float) -> dict:
    """與 index.html valOffers() 相同。業務規則：
    - 合理價取可比案例分位 0.5 + 0.15·H（賣方市場往上、買方市場往下），保守／積極各 ∓0.4
    - 要翻修時扣掉裝潢預算的 30%／60%
    - 三個出價都不超過開價"""
    o, fin = D.v['offer'], D.fin
    qf = 0.5 + o['shift'] * H
    alpha = [0, 0.3, 0.6][cond]
    cl = lambda q: max(0.05, min(0.95, q))
    val = lambda q: est['q'](cl(q)) * (1 + est['poi']) * ping - alpha * (reno or 0)
    raw = [val(qf - o['band']), val(qf), val(qf + o['band'])]
    cap = ask if ask else math.inf
    r = fin['bargain_rate']['value'] * (1 - 0.5 * H)
    return {'raw': raw, 'out': [min(x, cap) for x in raw], 'capped_by_ask': any(x > cap for x in raw),
            'band': [est['q'](0.25) * (1 + est['poi']) * ping, est['q'](0.75) * (1 + est['poi']) * ping],
            'mid': est['q'](0.5) * (1 + est['poi']) * ping, 'bargain_rate': r,
            'expected_deal': ask * (1 - r) if ask else None}


def amort(P, n, rate):
    """本息平均攤還，回傳每月付款（與 index.html amort() 在固定利率、無寬限期時相同）"""
    out, b = [], P
    for m in range(n):
        r = rate / 1200; it = b * r; k = n - m
        p = b * r / (1 - (1 + r) ** -k) if r else b / k
        out.append(p); b -= p - it
    return out


def loan(D: Data, price: float, down: float | None, years: int, rate: float, income: float | None, mgmt: float) -> dict:
    """與 index.html valLoan()（一般房貸）相同；price、down 單位萬，月付單位元"""
    fin = D.fin
    ltv = fin['ltv']['value']
    down = price * (1 - ltv) if down is None else down
    L = max(0.0, min(ltv * price, price - down))
    n = max(12, round(years * 12))
    pay = amort(L * 1e4, n, rate)[0] if L else 0.0
    stress = amort(L * 1e4, n, rate + 1)[0] if L else 0.0
    return {'price': price, 'loan': L, 'down_payment': price - L, 'monthly_payment': pay, 'stress_payment': stress,
            'burden_ratio': (pay + mgmt) / income if income else None,
            'cash_needed': price - L + price * fin['closing_cost']['value']}


def evaluate(listing, cond: int, reno: float, finance: dict) -> dict:
    """完整評估。可比案例不足時丟 InsufficientComps（業務規則：少於 10 筆不給出價）"""
    D = load()
    pt = (listing.lat, listing.lon)
    sub = {'pt': pt, 'dist': listing.district, 't': listing.type, 'ping': listing.ping, 'age': listing.age,
           'fl': listing.floor, 'tot': listing.total_floors, 's': poi_score(D, pt)}
    est = estimate(D, sub)
    if not est['ok']:
        raise InsufficientComps(est['n'], est['need'])
    mk = market_h(D, listing.district, listing.type)
    off = offers(D, est, mk['h'], listing.ping, listing.ask_price, cond, reno)
    fin = finance or {}
    ln = loan(D, off['out'][1], fin.get('down_payment'), fin.get('years') or D.fin['years'],
              fin.get('rate') if fin.get('rate') is not None else D.fin['mortgage_rate']['value'],
              fin.get('monthly_income'), fin.get('management_fee') or 0)
    r1, r0 = (lambda x: round(x, 1)), (lambda x: round(x))
    return {
        'model_version': D.version, 'data_through': D.v['through'],
        'offer': {'conservative': r1(off['out'][0]), 'reasonable': r1(off['out'][1]), 'aggressive': r1(off['out'][2]),
                  'capped_by_ask': off['capped_by_ask'], 'unit': '萬'},
        'market_band': {'p25': r1(off['band'][0]), 'p50': r1(off['mid']), 'p75': r1(off['band'][1])},
        'expected_deal_from_ask': r1(off['expected_deal']) if off['expected_deal'] else None,
        'market': {'signal': round(mk['h'], 3), 'label': mk['label'], 'parts': {k: round(x, 3) for k, x in mk['parts'].items()},
                   'bargain_rate': round(off['bargain_rate'], 4)},
        'comparables': {'n': est['n'], 'radius_m': est['radius']},
        'location': {'district': listing.district, 'poi_score': round(sub['s'], 3), 'poi_adjust': round(est['poi'], 4)},
        'loan': {'price': r1(ln['price']), 'loan': r1(ln['loan']), 'down_payment': r1(ln['down_payment']),
                 'monthly_payment': r0(ln['monthly_payment']), 'stress_payment_plus_1pct': r0(ln['stress_payment']),
                 'burden_ratio': round(ln['burden_ratio'], 3) if ln['burden_ratio'] is not None else None,
                 'cash_needed': r1(ln['cash_needed'])},
        'backtest': {k: D.v['backtest'][k] for k in ('test_from', 'n', 'mdape', 'p80_ape', 'hit_10_90')},
    }
