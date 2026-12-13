"""API 的出價結果要和 app（index.html）完全一樣：從 index.html 抽出 estimate()、marketH()、valOffers()、valLoan() 等原始 JS，
用 Node 跑同一批物件，和 Python 的結果逐項比對。改了前端估價公式卻沒改 API（或反過來）時這裡會失敗。"""
import json
import random
import re
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from app import config, valuation
from app.geo import district_of

FUNCS = ['wquantile', 'quantile', 'distM', 'poiNear', 'poiScore', 'modelX', 'floorPen', 'similarity', 'estimate',
         'marketH', 'valOffers', 'amort', 'valLoan']


def js_function(src: str, name: str) -> str:
    i = src.index(f'function {name}(')
    j = src.index('{', i); depth = 0
    for k in range(j, len(src)):
        depth += {'{': 1, '}': -1}.get(src[k], 0)
        if depth == 0:
            return src[i:k + 1]
    raise ValueError(name)


def subjects(n=80, seed=7):
    """隨機抽臺北市內的物件條件（固定種子，結果可重現）"""
    rnd, out = random.Random(seed), []
    while len(out) < n:
        lat, lon = rnd.uniform(24.99, 25.13), rnd.uniform(121.50, 121.62)
        d = district_of(lat, lon)
        if not d:
            continue
        t = rnd.randrange(3)
        tot = rnd.choice([4, 5]) if t == 2 else rnd.randint(6, 10) if t == 1 else rnd.randint(11, 25)
        out.append({'lat': round(lat, 5), 'lon': round(lon, 5), 'dist': d, 't': t, 'ping': round(rnd.uniform(18, 50), 1),
                    'age': rnd.randint(2, 50), 'fl': rnd.randint(1, tot), 'tot': tot,
                    'ask': rnd.choice([None, rnd.randint(1500, 4500)]), 'cond': rnd.randrange(3), 'reno': rnd.choice([0, 80, 200])})
    return out


@pytest.mark.skipif(not shutil.which('node'), reason='需要 Node.js')
def test_api_matches_app_javascript(tmp_path):
    html = (config.REPO / 'index.html').read_text(encoding='utf-8')
    code = '\n'.join(js_function(html, f) for f in FUNCS)
    subs = subjects()
    runner = f"""
const fs=require('fs'),D='{config.DATA_DIR}/';
const rp=JSON.parse(fs.readFileSync(D+'realprice.json')),v=JSON.parse(fs.readFileSync(D+'valuation.json')),
      fin=JSON.parse(fs.readFileSync('{config.FINANCE_JSON}')),city=JSON.parse(fs.readFileSync(D+'city.json')).layers;
const VALDATA={{sales:rp.sales.map(a=>({{pt:[a[0],a[1]],ym:a[2],dist:rp.districts[a[3]],t:a[4],ping:a[5],age:a[6],fl:a[7],tot:a[8],up:a[9],s:a[10],e:a[11]}})),types:rp.types,v,fin}};
const data=id=>(city[id]||[]).map(f=>({{center:f.c,polys:f.p||null}}));
{code}
const out=[];
for(const s of {json.dumps(subs, ensure_ascii=False)}){{
  const V={{pt:[s.lat,s.lon],dist:s.dist,form:{{t:s.t,ping:s.ping,age:s.age,fl:s.fl,tot:s.tot,ask:s.ask==null?'':s.ask,cond:s.cond,reno:s.reno||''}},
           fin:{{down:'',years:fin.years,rate:fin.mortgage_rate.value,income:'',mgmt:'',mode:'std',fam:0,grace:0}}}};
  V.s=poiScore(V.pt);V.est=estimate({{pt:V.pt,dist:V.dist,t:s.t,ping:s.ping,age:s.age,fl:s.fl,tot:s.tot,s:V.s}});V.mk=marketH(V.dist,s.t);
  if(!V.est.ok){{out.push({{ok:false,n:V.est.n,s:V.s}});continue;}}
  V.off=valOffers(V);const L=valLoan(V,V.off.out[1]);
  out.push({{ok:true,s:V.s,n:V.est.n,radius:V.est.radius,poi:V.est.poi,H:V.mk.H,out:V.off.out,band:V.off.band,mid:V.off.mid,L:L.L,pay:L.pay,stress:L.stress}});
}}
console.log(JSON.stringify(out));
"""
    f = tmp_path / 'run.js'
    f.write_text(runner, encoding='utf-8')
    js = json.loads(subprocess.run(['node', str(f)], capture_output=True, text=True, check=True, timeout=120).stdout)

    D = valuation.load()
    close = lambda a, b: abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b))
    compared = 0
    for s, j in zip(subs, js):
        l = SimpleNamespace(lat=s['lat'], lon=s['lon'], district=s['dist'], type=s['t'], ping=s['ping'], age=s['age'],
                            floor=s['fl'], total_floors=s['tot'], ask_price=s['ask'])
        sc = valuation.poi_score(D, (l.lat, l.lon))
        assert close(sc, j['s']), s
        sub = {'pt': (l.lat, l.lon), 'dist': l.district, 't': l.type, 'ping': l.ping, 'age': l.age, 'fl': l.floor, 'tot': l.total_floors, 's': sc}
        est = valuation.estimate(D, sub)
        assert est['ok'] == j['ok'] and est['n'] == j['n'], s
        if not j['ok']:
            continue
        mk = valuation.market_h(D, l.district, l.type)
        off = valuation.offers(D, est, mk['h'], l.ping, l.ask_price, s['cond'], s['reno'])
        ln = valuation.loan(D, off['out'][1], None, D.fin['years'], D.fin['mortgage_rate']['value'], None, 0)
        assert est['radius'] == j['radius'] and close(est['poi'], j['poi']) and close(mk['h'], j['H'])
        for a, b in zip(off['out'] + off['band'] + [off['mid']], j['out'] + j['band'] + [j['mid']]):
            assert close(a, b), (s, a, b)
        assert close(ln['loan'], j['L']) and close(ln['monthly_payment'], j['pay']) and close(ln['stress_payment'], j['stress'])
        compared += 1
    assert compared >= 25, f'只比對到 {compared} 筆有出價的物件'
