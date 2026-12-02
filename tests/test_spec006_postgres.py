"""Opt-in integration checks against a dedicated local SPEC006 database only."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

import db
from crm import domain, store
from web import history
from tests.test_crm_domain import row


def checked_dsn(value):
    info=conninfo_to_dict(value)
    if (info.get('host')!='127.0.0.1' or info.get('hostaddr') not in (None,'127.0.0.1')
            or info.get('port')!='55466' or info.get('dbname')!='ir_spec006_test'):
        raise ValueError('Integration tests accept only local ir_spec006_test on port 55466')
    # Explicit address also overrides a PGHOSTADDR inherited from the environment.
    return make_conninfo(value,hostaddr='127.0.0.1')


class DatabaseGuardTests(unittest.TestCase):
    def test_remote_hostaddr_is_rejected_before_connection(self):
        with self.assertRaises(ValueError):
            checked_dsn('host=127.0.0.1 hostaddr=192.0.2.1 port=55466 dbname=ir_spec006_test')

    def test_loopback_address_is_pinned(self):
        result=checked_dsn('host=127.0.0.1 port=55466 dbname=ir_spec006_test')
        self.assertEqual(conninfo_to_dict(result)['hostaddr'],'127.0.0.1')


@unittest.skipUnless(os.environ.get('IR_TEST_DATABASE_URL'), 'set dedicated IR_TEST_DATABASE_URL for PostgreSQL acceptance')
class PostgresAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.base=checked_dsn(os.environ['IR_TEST_DATABASE_URL'])
        self.schema='spec006_'+uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as conn:
            conn.execute('CREATE SCHEMA '+self.schema)
        self.dsn=make_conninfo(self.base,options='-csearch_path='+self.schema)
        self.env=patch.dict(os.environ,{'DATABASE_URL':self.dsn})
        self.env.start()
        self.addCleanup(self.clean_schema)
        with db.connect() as conn: db.init_schema(conn)
    def clean_schema(self):
        self.env.stop()
        with psycopg.connect(self.base,autocommit=True) as conn:
            conn.execute('DROP SCHEMA '+self.schema+' CASCADE')

    def uploaded(self,rows):
        with patch.object(domain,'read_xlsx',return_value=rows):
            return store.upload(b'synthetic','synthetic.xlsx')

    def snapshot(self):
        with db.connect() as conn:
            return (conn.execute('SELECT data,revision FROM crm_dataset').fetchone(),
                    conn.execute('SELECT count(*) FROM crm_history').fetchone()[0])

    def test_atomic_import_and_history_error_rollback(self):
        _,report=self.uploaded([row()])
        self.assertEqual(report['public_summary']['projects'],1)
        before=self.snapshot()
        with db.connect() as conn:
            conn.execute("""CREATE FUNCTION reject_history() RETURNS trigger LANGUAGE plpgsql AS $$
                         BEGIN RAISE EXCEPTION 'synthetic history failure'; END; $$""")
            conn.execute('CREATE TRIGGER reject_history BEFORE INSERT ON crm_history FOR EACH ROW EXECUTE FUNCTION reject_history()')
        with self.assertRaises(psycopg.Error): self.uploaded([row(2)])
        self.assertEqual(self.snapshot(),before)
        # Reconnecting proves the snapshot/summary survive a new database session.
        with db.connect() as conn:
            report=conn.execute("SELECT report FROM crm_history WHERE kind='import'").fetchone()[0]
            self.assertEqual(report['public_summary']['audiences'],1)

    def test_concurrent_imports_count_novelty_once(self):
        with patch.object(domain,'read_xlsx',return_value=[row()]):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results=list(pool.map(lambda _:store.upload(b'synthetic','synthetic.xlsx'),range(2)))
        self.assertEqual(sorted(r[1]['public_summary']['projects'] for r in results),[0,1])
        self.assertEqual(sorted(r[1]['public_summary']['audiences'] for r in results),[0,1])
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM crm_history WHERE kind='import'").fetchone()[0],2)

    def test_old_reports_are_read_without_initializing_snapshot(self):
        state,report=domain.import_rows(domain.empty_state(),[row(),row()])
        old={key:state[key] for key in ('projects','aliases')}
        with db.connect() as conn:
            conn.execute('UPDATE crm_dataset SET data=%s',(Jsonb(old),))
            conn.execute("INSERT INTO crm_history(kind,filename,report) VALUES ('import','PRIVATE.xlsx',%s)",(Jsonb(report),))
        before=self.snapshot()
        with db.connect() as conn: page=history.updates(conn)
        self.assertEqual(self.snapshot(),before)
        summary=page['days'][0]['crm'][0]
        self.assertEqual(summary['projects'],1)
        self.assertIsNotNone(summary['start'])
        self.assertNotIn('PRIVATE',str(page))
        self.assertNotIn('PN1',str(page))

    def seed_research(self):
        with db.connect() as conn:
            source=conn.execute("INSERT INTO sources(name,kind,url) VALUES ('Synthetic','html','https://example.org') RETURNING id").fetchone()[0]
            base=datetime(2026,12,2,12,tzinfo=timezone.utc)
            for index in range(32):
                mid=conn.execute("""INSERT INTO materials(source_id,url,title,published_at,status,processed_prompt_version)
                    VALUES (%s,%s,%s,%s,'done','spec006-new') RETURNING id""",
                    (source,f'https://example.org/{index}',f'Study {index}',base-timedelta(days=index))).fetchone()[0]
                for number in range(7 if index==0 else 1):
                    conn.execute("""INSERT INTO findings(material_id,finding_index,summary,model,prompt_version,
                        indicator_type,value,audience,percent_base,created_at,population_scope,is_primary,primary_reason,primary_rank,evidence,topic)
                        VALUES (%s,%s,%s,'synthetic','spec006-new','population_share','38%%','Adults','Adults',%s,'base',true,'Main result',%s,'Quote','Shopping')""",
                        (mid,number+1,f'Current finding {index}/{number}',base-timedelta(days=index),number+1))
                if index==0:
                    conn.execute("""INSERT INTO findings(material_id,finding_index,summary,model,prompt_version,
                       indicator_type,value,audience,percent_base,created_at,population_scope,is_primary,primary_reason)
                       VALUES (%s,1,'OUTDATED','synthetic','spec006-old','population_share','38%%','Adults','Adults',%s,'base',true,'Main result')""",
                       (mid,base-timedelta(days=40)))

    def test_actual_sql_versions_daily_history_and_whole_material_pages(self):
        self.seed_research()
        with db.connect() as conn:
            first=history.updates(conn)
            second=history.updates(conn,datetime.fromisoformat(first['next_before']).date())
            archive=history.research(conn,1)
            archive2=history.research(conn,2)
        self.assertEqual(len(first['days']),30)
        self.assertEqual(len(second['days']),2)
        self.assertEqual(sum(d['count'] for d in first['days']+second['days']),36)
        self.assertNotIn('OUTDATED',str(first)+str(second))
        self.assertEqual(len(archive['materials']),20)
        self.assertTrue(archive['has_more'])
        self.assertEqual(len(archive2['materials']),12)
        self.assertFalse(archive2['has_more'])
        self.assertEqual(len(archive['materials'][0]['findings']),5)
        self.assertEqual(str(second['days'][-1]['date']),'2026-10-23')

    def test_manual_decision_then_import_first_public_admission(self):
        _,first=self.uploaded([row(),row(2,audience='Женщины')])
        saved=deepcopy(first['public_summary'])
        with db.connect() as conn:
            state=conn.execute('SELECT data FROM crm_dataset').fetchone()[0]
        fingerprint=domain.identity(state['projects']['PN2']['data'])
        store.decision('PN2','different',fingerprint)
        _,second=self.uploaded([row(2,audience='Женщины')])
        self.assertEqual(second['public_summary']['projects'],1)
        with db.connect() as conn:
            first_saved=conn.execute("SELECT report FROM crm_history WHERE kind='import' ORDER BY id LIMIT 1").fetchone()[0]
        self.assertEqual(first_saved['public_summary'],saved)


if __name__=='__main__': unittest.main()
