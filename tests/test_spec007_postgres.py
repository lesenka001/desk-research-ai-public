"""SPEC007 integration: isolated local database, never production."""
import os
import threading
import unittest
from unittest.mock import patch

import db
from crm import search as engine, search_data as data
from tests.test_crm_domain import row
from tests import test_spec006_postgres as pg
from tests.test_crm_search_routing import route
from tests.test_crm_search import query_answer
from crm import search_index as index,search_routing as routing


@unittest.skipUnless(os.environ.get('IR_TEST_DATABASE_URL'), 'set dedicated local IR_TEST_DATABASE_URL')
class SearchPostgresTests(unittest.TestCase):
    setUp=pg.PostgresAcceptanceTests.setUp
    clean_schema=pg.PostgresAcceptanceTests.clean_schema
    uploaded=pg.PostgresAcceptanceTests.uploaded
    snapshot=pg.PostgresAcceptanceTests.snapshot

    def test_prepare_reconnect_search_and_no_crm_writes(self):
        self.uploaded([row(),row(2,ir=30,end='2026-12-01')])
        before=self.snapshot()
        group=data.read_groups()[0]
        data.save_profile(data.profile_key(group,engine.model()),{'behavior':'Кофе','conditions':''})
        def answer(system,payload,*args,**kwargs):
            if 'audiences' in payload:
                return {'routes':[dict(route(),id=a['id']) for a in payload['audiences']]}
            if 'candidates' not in payload:return query_answer()
            return {'behavior_specified':True,'matches':[dict(id=payload['candidates'][0]['id'],score=95,
                    reason='Тот же опыт',differences='Возраст',description_index=0)]}
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'), patch.object(engine,'chat',side_effect=answer):
            engine.prepare_once()
            index.read_status(engine.model(),routing.VERSION)
            result=engine.search('Покупатели кофе дома')
            self.assertEqual(result['results'][0]['mean'],25)
            # A new session sees profiles, without another model preparation.
            with patch.object(engine,'chat',side_effect=AssertionError('cached profiles expected')):
                engine.prepare_once()
        self.assertEqual(self.snapshot(),before)
        with db.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM crm_search_profiles').fetchone()[0],1)

    def test_two_indexers_lock_and_excluded_group_invalidates_readiness(self):
        self.uploaded([row()])
        entered,release=threading.Event(),threading.Event()
        def answer(_,payload,*args):
            entered.set();release.wait(3)
            return {'routes':[dict(route(),id=a['id']) for a in payload['audiences']]}
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'),patch.object(engine,'chat',side_effect=answer) as api:
            thread=threading.Thread(target=engine.prepare_once)
            thread.start()
            self.assertTrue(entered.wait(3))
            engine.prepare_once()
            self.assertEqual(api.call_count,1)
            release.set();thread.join(5)
            self.assertFalse(thread.is_alive())
        self.uploaded([row(ir=0)])
        self.assertEqual(data.read_groups(),[])
        engine.prepare_once()
        self.assertEqual(index.read_status(engine.model(),routing.VERSION)['total'],0)

    def test_invalid_extra_route_does_not_hide_complete_source(self):
        self.uploaded([row(),row(2,aorg='200',audience='Покупатели хлеба')])
        before=self.snapshot()
        def answer(_,payload,*args):
            return {'routes':[dict(route(),id=a['id'],summary='' if 'хлеба' in a['descriptions'][0] else 'Кофе')
                                for a in payload['audiences']]}
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'),patch.object(engine,'chat',side_effect=answer):
            engine.prepare_once()
        with db.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM crm_search_routes').fetchone()[0],1)
        self.assertEqual(self.snapshot(),before)
        info=index.read_status(engine.model(),routing.VERSION)
        self.assertEqual((info['total'],info['enriched']),(2,1))
