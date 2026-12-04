"""Only the guarded isolated local database is accepted."""
import os
import unittest
import time
from unittest.mock import patch

import db
from psycopg.types.json import Jsonb
from crm import search_data as data, search_index as index
from tests.test_crm_search_routing import route
from tests.test_crm_domain import row
from tests import test_spec006_postgres as pg

MODEL,VERSION='synthetic','route-test-v1'


@unittest.skipUnless(os.environ.get('IR_TEST_DATABASE_URL'),'set dedicated local IR_TEST_DATABASE_URL')
class RoutingProjectionTests(unittest.TestCase):
    setUp=pg.PostgresAcceptanceTests.setUp
    clean_schema=pg.PostgresAcceptanceTests.clean_schema
    uploaded=pg.PostgresAcceptanceTests.uploaded
    snapshot=pg.PostgresAcceptanceTests.snapshot

    def test_fresh_empty_crm_has_complete_empty_projection_without_owner_login(self):
        before=self.snapshot()
        self.assertTrue(index.sync_projection(MODEL,VERSION))
        self.assertEqual(index.read_status(MODEL,VERSION)['total'],0)
        self.assertEqual(self.snapshot(),before)

    def test_complete_projection_reuses_profiles_and_does_not_write_crm(self):
        self.uploaded([row(),row(2,aorg='200',audience='Покупатели кофе')])
        groups=data.read_groups()
        data.save_profile(data.profile_key(groups[0],MODEL),{'behavior':'Кофе','conditions':''})
        before=self.snapshot()
        self.assertTrue(index.sync_projection(MODEL,VERSION))
        self.assertFalse(index.sync_projection(MODEL,VERSION))
        with data.connection() as conn:
            info=index.status(conn,MODEL,VERSION)
            self.assertEqual((info['total'],info['enriched']),(2,0))
            self.assertEqual(conn.execute("SELECT count(*) FROM crm_search_groups WHERE document @@ plainto_tsquery('russian','кофе')").fetchone()[0],1)
            self.assertEqual(conn.execute("SELECT count(*) FROM crm_search_groups WHERE profile<>'{}'::jsonb").fetchone()[0],1)
        found,_=index.facts([g['id'] for g in groups],info['revision'],MODEL,VERSION)
        self.assertEqual(len(found),2)
        self.assertEqual(self.snapshot(),before)

    def test_changed_source_does_not_publish_stale_stage(self):
        self.uploaded([row()]);index.sync_projection(MODEL,VERSION)
        with data.connection() as conn:revision=index.status(conn,MODEL,VERSION)['revision']
        def changed():self.uploaded([row(2,aorg='200')])
        self.assertFalse(index.publish_projection(data.read_groups(),revision,MODEL,VERSION,before_publish=changed))
        with data.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM crm_search_groups').fetchone()[0],1)
            with self.assertRaises(data.NotReady):index.status(conn,MODEL,VERSION)
        index.sync_projection(MODEL,VERSION)
        with data.connection() as conn:self.assertEqual(index.status(conn,MODEL,VERSION)['total'],2)

    def test_route_update_and_removed_group_do_not_leave_stale_facts(self):
        self.uploaded([row()]);index.sync_projection(MODEL,VERSION)
        item=index.pending(MODEL,VERSION)[0]
        index.save_route(item['id'],dict(domains=['food'],actions=['purchase'],terms=['кофе'],summary='Кофе'))
        with data.connection() as conn:self.assertEqual(index.status(conn,MODEL,VERSION)['enriched'],1)
        self.uploaded([row(ir=0)])
        with data.connection() as conn:
            with self.assertRaises(data.NotReady):index.status(conn,MODEL,VERSION)
        index.sync_projection(MODEL,VERSION)
        with data.connection() as conn:self.assertEqual(index.status(conn,MODEL,VERSION)['total'],0)

    def test_failed_publication_rolls_back_projection_and_keeps_crm(self):
        self.uploaded([row()]);index.sync_projection(MODEL,VERSION)
        self.uploaded([row(2,aorg='200')])
        before=self.snapshot()
        with data.connection() as conn:
            previous=conn.execute('SELECT revision,total FROM crm_search_state').fetchone()
            conn.execute("CREATE FUNCTION reject_projection() RETURNS trigger LANGUAGE plpgsql AS $$ "
                         "BEGIN RAISE EXCEPTION 'synthetic'; END; $$")
            conn.execute('CREATE TRIGGER reject_projection BEFORE INSERT ON crm_search_groups '
                         'FOR EACH ROW EXECUTE FUNCTION reject_projection()')
        with self.assertRaises(Exception):index.sync_projection(MODEL,VERSION)
        with data.connection() as conn:
            self.assertEqual(conn.execute('SELECT revision,total FROM crm_search_state').fetchone(),previous)
            self.assertEqual(conn.execute('SELECT count(*) FROM crm_search_groups').fetchone()[0],1)
        self.assertEqual(self.snapshot(),before)

    def test_wrong_route_does_not_hide_global_semantic_terms(self):
        self.uploaded([row(audience='Готовят эспрессо дома'),row(2,aorg='200',audience='Используют мобильный банк')])
        index.sync_projection(MODEL,VERSION)
        groups=data.read_groups()
        coffee=next(g for g in groups if g['aorg']=='100')
        key=index.route_key(coffee,MODEL,VERSION)
        index.save_route(key,dict(route(),domains=['transport']))
        _,found=index.candidates(dict(route(),primary_terms=['кофе']),'Покупают зерновой кофе',MODEL,VERSION)
        self.assertEqual([g['aorg'] for g in found],['100'])

    def test_missing_route_is_still_searchable_by_complete_source(self):
        self.uploaded([row(audience='Покупатели кофе без сахара')]);index.sync_projection(MODEL,VERSION)
        info,found=index.candidates(dict(route(),primary_terms=['кофе']),'Кофе',MODEL,VERSION)
        self.assertEqual(info['enriched'],0)
        self.assertEqual([g['aorg'] for g in found],['100'])

    def test_format_change_rebuilds_document_and_cached_route_survives(self):
        self.uploaded([row()]);index.sync_projection(MODEL,VERSION)
        g=data.read_groups()[0];index.save_route(index.route_key(g,MODEL,VERSION),route())
        with data.connection() as conn:revision=index.status(conn,MODEL,VERSION)['revision']
        with patch.object(index,'DOCUMENT_SQL',"to_tsvector('russian','тестовыйформат')"):
            self.assertTrue(index.publish_projection([g],revision,MODEL,VERSION))
        with data.connection() as conn:
            self.assertTrue(conn.execute("SELECT document @@ plainto_tsquery('russian','тестовыйформат') FROM crm_search_groups").fetchone()[0])
            self.assertEqual(index.status(conn,MODEL,VERSION)['enriched'],1)

    def test_error_after_upsert_rolls_back_all_derivative_changes(self):
        self.uploaded([row()]);index.sync_projection(MODEL,VERSION)
        self.uploaded([row(2,aorg='200')]);before=self.snapshot()
        with data.connection() as conn:
            old=conn.execute('SELECT id,facts,document FROM crm_search_groups ORDER BY id').fetchall()
            state=conn.execute('SELECT revision,total FROM crm_search_state').fetchone()
            conn.execute("CREATE FUNCTION reject_state() RETURNS trigger LANGUAGE plpgsql AS $$ "
                         "BEGIN RAISE EXCEPTION 'synthetic'; END; $$")
            conn.execute('CREATE TRIGGER reject_state BEFORE UPDATE ON crm_search_state FOR EACH ROW EXECUTE FUNCTION reject_state()')
        with self.assertRaises(Exception):index.sync_projection(MODEL,VERSION)
        with data.connection() as conn:
            self.assertEqual(conn.execute('SELECT id,facts,document FROM crm_search_groups ORDER BY id').fetchall(),old)
            self.assertEqual(conn.execute('SELECT revision,total FROM crm_search_state').fetchone(),state)
        self.assertEqual(self.snapshot(),before)

    def test_each_query_uses_remaining_overall_budget(self):
        started=time.monotonic()
        with self.assertRaises(data.DeadlineExceeded):
            with data.connection(started+.2) as conn:
                conn.execute('SELECT pg_sleep(.12)')
                conn.execute('SELECT pg_sleep(.12)')
        self.assertLess(time.monotonic()-started,.6)

    def test_route_pool_keeps_old_buyer_among_many_recent_planners(self):
        rows=[row(i+1,aorg=str(1000+i),audience=f'Планируют покупку кофе, сценарий {i}',end='2026-12-01') for i in range(140)]
        rows.append(row(999,aorg='999',audience='Покупают кофе, давний опыт',end='2025-01-01'))
        self.uploaded(rows)
        groups=data.read_groups()
        with data.connection() as conn:
            with conn.transaction():
                for g in groups:
                    metadata=dict(route(),actions=['purchase'] if g['aorg']=='999' else ['plan'])
                    conn.execute('INSERT INTO crm_search_routes(key,metadata) VALUES(%s,%s)',
                                 (index.route_key(g,MODEL,VERSION),Jsonb(metadata)))
        index.sync_projection(MODEL,VERSION)
        _,found=index.candidates(dict(route(),primary_terms=['кофе']),'Покупатели кофе',MODEL,VERSION)
        self.assertIn('999',[g['aorg'] for g in found])

    def test_pending_groups_share_one_route_job_and_failures_move_to_back(self):
        self.uploaded([row(i+1,aorg=str(2000+i)) for i in range(35)])
        index.sync_projection(MODEL,VERSION)
        self.assertEqual(len(index.pending(MODEL,VERSION)),1)
        # A new, distinct source is not starved by a repeatedly failed shared key.
        first=index.pending(MODEL,VERSION)[0]['id'];index.mark_attempt([first])
        self.uploaded([row(100,aorg='3000',audience='Используют мобильный банк')])
        index.sync_projection(MODEL,VERSION)
        self.assertNotEqual(index.pending(MODEL,VERSION,1)[0]['id'],first)
