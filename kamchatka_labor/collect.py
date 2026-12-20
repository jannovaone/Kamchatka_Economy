import argparse, csv, json, os, time
from pathlib import Path
from datetime import datetime, timezone
import requests

FIELDS='source id title employer employer_id inn settlement address lat lon salary_min salary_max currency gross category experience education schedule employment published_at url'.split()
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'data'
S=requests.Session(); S.headers['User-Agent']='KamchatkaEconomyResearch/1.0'

def get(url, params=None, hh=False):
    headers={}
    if hh:
        headers['HH-User-Agent']=os.getenv('HH_USER_AGENT','KamchatkaEconomyResearch/1.0')
        if os.getenv('HH_TOKEN'): headers['Authorization']='Bearer '+os.environ['HH_TOKEN']
    for i in range(3):
        try:
            r=S.get(url,params=params,headers=headers,timeout=40)
            if r.status_code not in (429,500,502,503,504):
                r.raise_for_status(); return r.json()
            if i==2: r.raise_for_status()
            time.sleep(max(2**i, int(r.headers.get('Retry-After','0')) if r.headers.get('Retry-After','0').isdigit() else 0))
        except (requests.ConnectionError,requests.Timeout):
            if i==2: raise
            time.sleep(2**i)

def hh_area():
    def walk(nodes):
        for n in nodes:
            if n['name']=='Камчатский край': return n['id']
            result=walk(n.get('areas',[]))
            if result: return result
    area=walk(get('https://api.hh.ru/areas',hh=True))
    if not area: raise ValueError('Камчатский край не найден в справочнике HH')
    return area

def collect_hh(rows,meta):
    area=hh_area(); meta['region_code']=area
    for p in range(20):
        print(f" HH: страница {p + 1}, собрано {len(rows)} вакансий", flush=True)
        d=get('https://api.hh.ru/vacancies',{'area':area,'page':p,'per_page':100},hh=True)
        meta.setdefault('reported_total',d['found']); meta['last_reported_total']=d['found']
        for v in d['items']: rows[str(v['id'])]=v
        if p+1>=d['pages'] or not d['items']: break
        time.sleep(1)

def collect_trud(rows,meta):
    url='https://opendata.trudvsem.ru/api/v1/vacancies/region/4100000000000'
    meta['region_code']='4100000000000'
    for p in range(100):
        print(f"работа России: страница {p + 1}, собрано {len(rows)} вакансий" , flush=True)
        d=get(url,{'offset':p,'limit':100})
        if d.get('status') not in (None,'200',200): raise RuntimeError(str(d.get('status'))+' '+str(d.get('message','')))
        total=d.get('meta',{}).get('total'); meta.setdefault('reported_total',total); meta['last_reported_total']=total
        items=d['results']['vacancies']; old=len(rows)
        for item in items:
            v=item['vacancy']; rows[str(v['id'])]=v
        if not items or len(items)<100 or (total is not None and len(rows)>=int(total)): break
        if len(rows)==old: raise RuntimeError('Страница повторяется; сбор остановлен')
        time.sleep(1)

def normalize(source,v):
    def obj(x): return x if isinstance(x,dict) else {}
    if source=='hh':
        a=obj(v.get('address')); e=obj(v.get('employer')); s=obj(v.get('salary_range') or v.get('salary')); ar=obj(v.get('area'))
        return dict(source=source,id=v['id'],title=v.get('name'),employer=e.get('name'),employer_id=e.get('id'),settlement=a.get('city') or ar.get('name'),address=a.get('raw'),lat=a.get('lat'),lon=a.get('lng'),salary_min=s.get('from'),salary_max=s.get('to'),currency=s.get('currency'),gross=s.get('gross'),category='; '.join(x['name'] for x in v.get('professional_roles',[]) if 'name' in x),experience=obj(v.get('experience')).get('name'),schedule=obj(v.get('schedule')).get('name'),employment=obj(v.get('employment')).get('name'),published_at=v.get('published_at'),url=v.get('alternate_url'))
    e=obj(v.get('company')); r=obj(v.get('requirement')); cat=obj(v.get('category')); addresses=obj(v.get('addresses')).get('address',[])
    if isinstance(addresses,dict): addresses=[addresses]
    a=obj(addresses[0]) if len(addresses)==1 else {}
    return dict(source=source,id=v['id'],title=v.get('job-name'),employer=e.get('name'),inn=e.get('inn'),settlement=a.get('location') or a.get('city'),address=a.get('address'),lat=a.get('lat'),lon=a.get('lng'),salary_min=v.get('salary_min'),salary_max=v.get('salary_max'),currency='RUB',category=cat.get('specialisation'),experience=r.get('experience'),education=r.get('education'),schedule=v.get('schedule'),employment=v.get('employment'),published_at=v.get('creation-date'),url=v.get('vac_url'))

def run(source):
    rows={}; meta={'source':source,'collected_at':datetime.now(timezone.utc).isoformat(),'status':'ok'}
    try: (collect_hh if source=='hh' else collect_trud)(rows,meta)
    except Exception as e: meta.update(status='partial' if rows else 'failed',error=str(e))
    meta['collected']=len(rows)
    total=meta.get('reported_total')
    if total is not None and int(total)>0:
        meta['coverage_estimate']=len(rows)/int(total)
        if len(rows)<int(total) and meta['status']=='ok': meta['status']='partial'
    folder=OUT/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')/source; folder.mkdir(parents=True,exist_ok=True)
    (folder/'raw.json').write_text(json.dumps(list(rows.values()),ensure_ascii=False,indent=2),encoding='utf-8')
    with (folder/'vacancies.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=FIELDS); w.writeheader(); w.writerows(normalize(source,v) for v in rows.values())
    (folder/'metadata.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8'); print(json.dumps(meta,ensure_ascii=False,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--source',choices=['hh','trud','both'],default='both'); a=p.parse_args()
    for source in (['trud','hh'] if a.source=='both' else [a.source]): run(source)
