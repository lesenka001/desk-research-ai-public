"""Synthetic-only SPEC007 preview and opt-in live Open WebUI timing; no CRM DB."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch
from http.server import ThreadingHTTPServer

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from crm import domain, search as engine, search_data as data, search_index as index
from web.main import Handler
from web import search as views


def samples():
    texts=['Покупатели зернового кофе для дома за последние 3 месяца, 25–55 лет',
           'Покупатели растворимого кофе, Россия 18–60 лет',
           'Люди, не покупающие кофе и предпочитающие чай',
           'Закупщики кофе для офисов компаний',
           'Пользователи мобильного приложения банка',
           'Покупатели корма для собак',
           'Люди, планирующие впервые купить кофемашину',
           'Люди, заказывающие готовую еду домой несколько раз в неделю']
    rows=[domain.project([f'PN{257100+i}',str(330100+i),t,12+i*3,100+i*20,'2026-11-20'],i+2) for i,t in enumerate(texts)]
    rows.append(domain.project(['PN257150','330100',texts[0],18,350,'2026-12-01'],12))
    state,_=domain.import_rows(domain.empty_state(),rows)
    return data.project_groups(state)


def load_api_config():
    for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key,value=line.split('=',1)
            if key.strip() in ('OPENWEBUI_API_KEY','OPENWEBUI_BASE_URL','CRM_SEARCH_MODEL'):
                os.environ[key.strip()]=value.strip().strip('"').strip("'")


def measure(groups):
    load_api_config()
    started=time.monotonic()
    answer=engine.chat(engine.PROFILE_PROMPT,{'audiences':[dict(id=str(i),descriptions=g['descriptions'])
                       for i,g in enumerate(groups)]},time.monotonic()+58,3000)
    profiles=answer['profiles']
    if len(profiles)!=len(groups):raise RuntimeError('incomplete profiles')
    known={}
    for p in profiles:
        group=groups[int(p['id'])]
        known[data.profile_key(group,engine.model())]={'behavior':engine.bounded_text(p['behavior'],260),
                                                    'conditions':p['conditions']}
    report=dict(groups=len(groups),model=engine.model(),preparation_seconds=round(time.monotonic()-started,2),queries=[])
    info=dict(revision=1,total=len(groups),enriched=0)
    candidates=[dict(g,profile=known[data.profile_key(g,engine.model())],routing={}) for g in groups]
    with patch.object(index,'read_status',return_value=info), \
         patch.object(index,'candidates',return_value=(info,candidates)), \
         patch.object(index,'facts',return_value=({g['id']:g for g in groups},info)):
        for query in ['Покупают зерновой кофе и готовят его дома','Регулярно используют приложение своего банка',
                      'Покупают корм для своей собаки']:
            started=time.monotonic()
            try:
                result=engine.search(query)
                record=dict(query=query,seconds=round(time.monotonic()-started,2),
                            projects=[g['latest'] for g in result['results']])
            except Exception as error:
                record=dict(query=query,seconds=round(time.monotonic()-started,2),error=str(error))
            report['queries'].append(record)
            print(json.dumps(record,ensure_ascii=False),flush=True)
    target=ROOT/'_temp/spec007-api-timing.json'
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('REPORT',target,flush=True)


def demo(groups):
    selected=[]
    for g in groups:
        if g['aorg'] not in ('330100','330101'):continue
        selected.append(dict(g,matched_pn=g['latest'],matched_description=g['descriptions'][0],
                             reason='Покупка кофе для собственного потребления.',
                             differences='Отличаются возрастные границы и категория кофе.'))
    return {'empty':False,'results':selected,'behavior_specified':True}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--measure',action='store_true');args=parser.parse_args()
    groups=samples()
    if args.measure:
        measure(groups)
    else:
        original=views.search_page
        def page():
            return original().replace('<form id="crm-search-form"','<p class="preview-banner">Демонстрация · синтетические данные · результат формы фиксированный</p><form id="crm-search-form"')
        with patch.object(views,'search_page',side_effect=page),patch.object(engine,'search',return_value=demo(groups)):
            print('SYNTHETIC_PREVIEW http://127.0.0.1:8768/crm-search',flush=True)
            ThreadingHTTPServer(('127.0.0.1',8768),Handler).serve_forever()
