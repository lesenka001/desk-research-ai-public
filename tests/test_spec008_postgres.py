"""Only the guarded isolated local database is accepted."""
import os
import unittest
from unittest.mock import patch

import db
from crm import search_data as data, search_index as index
from tests.test_crm_domain import row
from tests import test_spec006_postgres as pg

MODEL,VERSION='synthetic','route-test-v1'


@unittest.skipUnless(os.environ.get('IR_TEST_DATABASE_URL'),'set dedicated local IR_TEST_DATABASE_URL')
class RoutingProjectionTests(unittest.TestCase):
    setUp=pg.PostgresAcceptanceTests.setUp
    clean_schema=pg.PostgresAcceptanceTests.clean_schema
    uploaded=pg.PostgresAcceptanceTests.uploaded
    snapshot=pg.PostgresAcceptanceTests.snapshot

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
