"""Guarded synthetic SQL/LLM scale checks; never connects to production CRM."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from crm import search as engine,search_data as data,search_index as index,search_routing as routing
from scripts.preview_search import samples,load_api_config
from tests import test_spec006_postgres as pg


def dataset(size):
    base=samples()[0]
    noise=['Покупают растворимый кофе в магазине для употребления на работе',
           'Планируют приобрести кофемашину, пока не готовят кофе дома',
           'Не покупают кофе, предпочитают чай и воду',
           'Покупают корм для домашних собак',
           'Пользуются картой банка для оплаты покупок',
           'Ездят на автомобиле на работу',
           'Покупают косметику и средства для кожи',
           'Посещают спортивный зал раз в неделю']
    groups=[]
    for i in range(size):
        g=deepcopy(base)
        description=noise[i%len(noise)]+f'. Синтетический сценарий {i}.'
        g.update(id=data.digest(['scale',i]),aorg=str(500000+i),descriptions=[description],
                 text_key=data.digest([description]),latest=f'PN{800000+i}',date='2026-12-01',
                 project_type='эдхок',count=1,known_count=1,n=150,mean=20,low=20,high=20)
        g['rows']=[dict(pn=g['latest'],aorg=g['aorg'],audience=description,date=g['date'],n=150,ir=20)]
        groups.append(g)
    target_specs=[
        ('900001','Покупают зерновой кофе для домашнего приготовления, не закупают для офиса',
         ['transport'],['purchase'],['кофе','эспрессо','домашнее приготовление'],'Готовят зерновой кофе дома'),
        ('900002','Выращивают орхидеи дома и ухаживают за комнатными растениями',
         [],[],[],''),
        ('900003','Ежедневно проверяют счета и переводят деньги с телефона',
         ['finance','digital'],['use'],['мобильный банк','банковское приложение'],'Пользуются приложением банка ежедневно'),
    ]
    metadata={}
    for g,spec in zip(groups[-3:],target_specs):
        aorg,description,domains,actions,terms,summary=spec
        g.update(aorg=aorg,descriptions=[description],text_key=data.digest([description]))
        g['rows'][0].update(aorg=aorg,audience=description)
        if summary:
            metadata[g['id']]=dict(domains=domains,actions=actions,terms=terms,summary=summary)
    return groups,metadata


def cases():
    def route(domains,actions,terms,primary):
        return dict(domains=domains,actions=actions,terms=terms,primary_terms=primary,
                    summary='Синтетический запрос',behavior_specified=True)
    return [
        ('Готовят эспрессо для себя дома','900001',route(['food'],['purchase','use'],['кофе','эспрессо','домашнее приготовление'],['кофе'])),
        ('Любители орхидей, которые выращивают их дома','900002',route(['home'],['care'],['орхидеи','комнатные растения'],['орхидеи'])),
        ('Каждый день пользуются банковским приложением','900003',route(['finance','digital'],['use'],['мобильный банк','банковское приложение'],['банковское приложение'])),
    ]


class PlanConnection:
    def __init__(self,conn):self.conn,self.plans=conn,[]
    def execute(self,sql,params=None):
        self.plans.append(self.conn.execute('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+sql,params).fetchone()[0])
        return self.conn.execute(sql,params)


def run_size(size,live):
    fixture=pg.PostgresAcceptanceTests('runTest')
    fixture.setUp()
    try:
        groups,metadata=dataset(size)
        model=engine.model()
        for g in groups:
            if g['id'] in metadata:
                index.save_route(index.route_key(g,model,routing.VERSION),metadata[g['id']])
        started=time.monotonic()
        if not index.publish_projection(groups,0,model,routing.VERSION):raise RuntimeError('not published')
        publication=round(time.monotonic()-started,3)
        with data.connection() as conn:conn.execute('ANALYZE crm_search_groups')
        checks=[]
        for query,expected,route in cases():
            started=time.monotonic()
            info,found=index.candidates(route,query,model,routing.VERSION,time.monotonic()+58)
            projects={g['aorg'] for g in found}
            check=dict(query=query,expected=expected,found=expected in projects,
                       groups=len(found),projects=len(projects),sql_seconds=round(time.monotonic()-started,3))
            if not check['found'] or len(projects)>60 or len(found)>120:
                raise AssertionError(check)
            checks.append(check)
        with data.connection() as conn:
            q=index.text_query(conn,['банковское приложение'])
            proxy=PlanConnection(conn)
            index.candidate_pool(proxy,q,[],[])
            q=index.text_query(conn,['кофе'])
            index.candidate_pool(proxy,q,['food'],['purchase'],True)
        result=dict(size=size,model=model,publication_seconds=publication,checks=checks,plans=proxy.plans)
        if live:
            # Real route parsing, SQL retrieval and two comparison calls. No source fixture mocks.
            live_checks=[]
            for query,expected,_ in cases():
                started=time.monotonic()
                calls=[]
                real_chat=engine.chat
                def traced_chat(system,payload,deadline,*args,**kwargs):
                    at=time.monotonic()
                    result=real_chat(system,payload,deadline,*args,**kwargs)
                    calls.append(dict(stage='final' if payload.get('final') else ('screen' if 'candidates' in payload else 'route'),
                                      input_chars=len(json.dumps(payload,ensure_ascii=False)),
                                      seconds=round(time.monotonic()-at,3)))
                    return result
                try:
                    with patch.object(engine,'chat',side_effect=traced_chat):
                        answer=engine.search(query)
                    projects=[g['aorg'] for g in answer['results']]
                    live_checks.append(dict(query=query,seconds=round(time.monotonic()-started,2),
                                            projects=projects,expected=expected,found=expected in projects,calls=calls))
                except Exception as error:
                    live_checks.append(dict(query=query,seconds=round(time.monotonic()-started,2),error=str(error),calls=calls))
            result['live']=live_checks
        print(json.dumps({k:v for k,v in result.items() if k!='plans'},ensure_ascii=False),flush=True)
        return result
    finally:
        fixture.doCleanups()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--sizes',nargs='+',type=int,default=[1144,10000,100000])
    parser.add_argument('--live',action='store_true')
    args=parser.parse_args()
    # Guard before fixture creation; the production DATABASE_URL is never used.
    pg.checked_dsn(os.environ['IR_TEST_DATABASE_URL'])
    if any(n<100 or n>100000 for n in args.sizes):raise ValueError('Synthetic benchmark: 100..100000 only')
    if args.live:load_api_config()
    results=[run_size(size,args.live) for size in args.sizes]
    target=ROOT/'_temp/spec008-scale-report.json'
    target.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    print('REPORT',target,flush=True)
    if args.live and any(not c.get('found') or c.get('seconds',0)>60 for r in results for c in r.get('live',[])):
        sys.exit('Live scale check failed; see report')
