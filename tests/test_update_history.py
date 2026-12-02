from contextlib import nullcontext
from datetime import date, datetime, timezone, timedelta
import unittest
from unittest.mock import patch

from bot.main import CURRENT_AUDIENCE_FINDING_SQL
from web import history


class Rows:
    def __init__(self, rows): self.rows = rows
    def fetchall(self): return self.rows


class Connection:
    def __init__(self, material_days=(), findings=(), ids=()):
        self.material_days, self.finding_rows, self.ids = material_days, findings, ids
        self.queries = []
    def transaction(self): return nullcontext()
    def execute(self, sql, params=()):
        self.queries.append((sql, params))
        if sql.startswith('SET TRANSACTION'): return Rows([])
        if 'AS first_seen' in sql: return Rows(self.material_days)
        if sql.startswith('SELECT m.id FROM materials'): return Rows(self.ids)
        if 'SELECT m.published_at' in sql:
            return Rows([r for r in self.finding_rows if r[2] in params[0]])
        raise AssertionError(sql)


def finding(mid=1, topic='Покупки', published=None):
    return (published, 'ФОМ', mid, 'Исследование', 'https://example.org',
            1, 1, 'Покупали', '38%', 'Россияне', 'Все взрослые',
            '38% совершали покупки', 'Цитата 38%', topic, 'direct')


class UpdateHistoryTests(unittest.TestCase):
    def test_moscow_boundary(self):
        self.assertEqual(history.day_of(datetime(2026, 12, 1, 21, tzinfo=timezone.utc)), date(2026, 12, 2))
        self.assertEqual(history.day_of(datetime(2026, 12, 1, 20, 59, tzinfo=timezone.utc)), date(2026, 12, 1))

    @patch.object(history, 'crm_events', return_value=[])
    def test_daily_count_and_topics_match_actual_rows(self, _):
        conn=Connection([(1,datetime(2026,12,1,21,tzinfo=timezone.utc)),
                         (2,datetime(2026,12,2,10,tzinfo=timezone.utc))],
                        [finding(),finding(2)])
        page=history.updates(conn)
        self.assertEqual(len(page['days']),1)
        day=page['days'][0]
        self.assertEqual(day['count'],2)
        self.assertEqual(day['topics'],['Покупки'])
        self.assertEqual(len(day['materials']),2)
        self.assertIsNone(page['next_before'])
        for sql,_ in conn.queries:
            self.assertFalse(sql.startswith(('INSERT','UPDATE','DELETE')))
        sql=next(sql for sql,_ in conn.queries if 'AS first_seen' in sql)
        self.assertIn('min(first_f.created_at)',sql)
        self.assertIn(CURRENT_AUDIENCE_FINDING_SQL,sql)

    @patch.object(history, 'crm_events', return_value=[])
    def test_thirty_nonempty_days_with_no_overlap(self, _):
        base=datetime(2026,12,2,tzinfo=timezone.utc)
        conn=Connection([(i,base-timedelta(days=i)) for i in range(32)],
                        [finding(i) for i in range(32)])
        first=history.updates(conn)
        second=history.updates(conn,date.fromisoformat(first['next_before']))
        self.assertEqual(len(first['days']),30)
        self.assertEqual(len(second['days']),2)
        self.assertFalse({d['date'] for d in first['days']} & {d['date'] for d in second['days']})
        self.assertIsNone(second['next_before'])

    @patch.object(history, 'crm_events')
    def test_public_crm_projection_strips_private_fields(self, events):
        events.return_value=[dict(date=date(2026,12,2),stamp=None,order=1,start=None,end=None,
                                  projects=None,audiences=3,filename='PRIVATE.xlsx',pn='PN123')]
        page=history.updates(Connection())
        self.assertNotIn('PRIVATE',str(page))
        self.assertNotIn('PN123',str(page))
        self.assertIsNone(page['days'][0]['crm'][0]['projects'])

    def test_archive_selects_whole_materials_before_findings(self):
        conn=Connection(ids=[(i,) for i in range(21)],findings=[finding(i) for i in range(21)])
        page=history.research(conn,2)
        self.assertEqual(len(page['materials']),20)
        self.assertTrue(page['has_more'])
        sql,params=next((s,p) for s,p in conn.queries if s.startswith('SELECT m.id FROM materials'))
        self.assertEqual(params,(20,))
        self.assertIn('LIMIT 21',sql)
        self.assertTrue(next(s for s,_ in conn.queries if 'SELECT m.published_at' in s).rstrip().endswith('f.id'))

    @patch.object(history, 'crm_events', return_value=[])
    def test_empty_history_is_distinct_from_exception(self, _):
        self.assertEqual(history.updates(Connection()),dict(days=[],next_before=None))
        with patch.object(history,'findings',side_effect=RuntimeError('DB failed')):
            with self.assertRaises(RuntimeError): history.updates(Connection())


if __name__ == '__main__': unittest.main()
