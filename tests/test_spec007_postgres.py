"""SPEC007 integration: isolated local database, never production."""
import os
import threading
import unittest
from unittest.mock import patch

import db
from crm import search as engine, search_data as data
from tests.test_crm_domain import row
from tests.test_spec006_postgres import PostgresAcceptanceTests


@unittest.skipUnless(os.environ.get('IR_TEST_DATABASE_URL'), 'set dedicated local IR_TEST_DATABASE_URL')
class SearchPostgresTests(unittest.TestCase):
    setUp=PostgresAcceptanceTests.setUp
    clean_schema=PostgresAcceptanceTests.clean_schema
    uploaded=PostgresAcceptanceTests.uploaded
    snapshot=PostgresAcceptanceTests.snapshot

    def test_prepare_reconnect_search_and_no_crm_writes(self):
        self.uploaded([row(),row(2,ir=30,end='2026-12-01')])
        before=self.snapshot()
        def answer(system,payload,*args):
            if 'audiences' in payload:
                return {'profiles':[dict(id=a['id'],behavior='Покупатели кофе',conditions='18-45') for a in payload['audiences']]}
            return {'behavior_specified':True,'matches':[dict(id=payload['candidates'][0]['id'],score=95,
                    reason='Тот же опыт',differences='Возраст',description_index=0)]}
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'), patch.object(engine,'chat',side_effect=answer):
            engine.prepare_once()
            engine.ready_groups()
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
            return {'profiles':[dict(id=a['id'],behavior='Кофе',conditions='') for a in payload['audiences']]}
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
        self.assertEqual(engine.ready_groups(),([],{}))

    def test_invalid_profile_is_not_saved_but_valid_independent_profile_survives(self):
        self.uploaded([row(),row(2,aorg='200',audience='Покупатели хлеба')])
        before=self.snapshot()
        def answer(_,payload,*args):
            return {'profiles':[dict(id=a['id'],behavior='' if 'хлеба' in a['descriptions'][0] else 'Кофе',conditions='')
                                for a in payload['audiences']]}
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'),patch.object(engine,'chat',side_effect=answer):
            with self.assertRaises(engine.SearchError):engine.prepare_once()
        with db.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM crm_search_profiles').fetchone()[0],1)
        self.assertEqual(self.snapshot(),before)
        with self.assertRaises(engine.SearchError):engine.ready_groups()
