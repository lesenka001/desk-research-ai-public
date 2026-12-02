from copy import deepcopy
import unittest

from crm import domain, public_history
from tests.test_crm_domain import row


def imported(rows, state=None, previous=()):
    state, report = domain.import_rows(state or domain.empty_state(), rows)
    public_history.attach(report, state, previous)
    return state, report


class PublicHistoryTests(unittest.TestCase):
    def test_one_hundred_pns_and_seventy_global_audiences(self):
        _, report = imported([row(i+1,aorg=str(1000+i),audience=f'Возраст {18+i%70} лет') for i in range(100)])
        self.assertEqual((report['public_summary']['projects'],report['public_summary']['audiences']),(100,70))

    def test_global_audiences_and_repeat(self):
        state, first = imported([row(), row(2, aorg='200')])
        self.assertEqual(first['public_summary']['projects'], 2)
        self.assertEqual(first['public_summary']['audiences'], 1)
        _, repeated = imported([row(), row(2, aorg='200')], state, [first])
        self.assertEqual(repeated['public_summary']['projects'], 0)
        self.assertEqual(repeated['public_summary']['audiences'], 0)
        self.assertTrue(repeated['public_summary']['visible'])

    def test_pending_excluded_and_period(self):
        state, report = imported([row(), row(2, audience='Другая ЦА'), row(3, ir=0)])
        summary = report['public_summary']
        self.assertEqual((summary['projects'], summary['audiences']), (1, 1))
        self.assertEqual(summary['start'], state['projects']['PN1']['data']['date'])
        self.assertEqual([r['public_admitted'] for r in report['rows']], [True, False, False])

    def test_only_pending_creates_no_public_event(self):
        state, first = imported([row()])
        _, second = imported([row(2, audience='Другая ЦА')], state, [first])
        self.assertFalse(second['public_summary']['visible'])

    def test_later_manual_decision_does_not_rewrite_old_summary(self):
        state, first = imported([row(), row(2, audience='Другая ЦА')])
        saved = deepcopy(first)
        fingerprint = domain.identity(state['projects']['PN2']['data'])
        state = domain.decide(state, 'PN2', 'different', fingerprint)
        state, second = imported([row(2, audience='Другая ЦА')], state, [first])
        self.assertEqual(first, saved)
        self.assertEqual(second['public_summary']['projects'], 1)
        self.assertEqual(second['public_summary']['audiences'], 1)

    def test_updated_pn_does_not_add_audience(self):
        state, first = imported([row()])
        # A valid change of description in a different aorg is accepted automatically.
        _, second = imported([row(aorg='200', audience='Женщины 18-60')], state, [first])
        self.assertEqual((second['public_summary']['projects'], second['public_summary']['audiences']), (0, 0))

    def test_normalization_retains_numeric_limits(self):
        _, report = imported([row(audience='Вариант: Мужчины 18–45 лет'),
                              row(2, aorg='200', audience='мужчины18-45лет'),
                              row(3, aorg='300', audience='Мужчины 18–55 лет')])
        self.assertEqual(report['public_summary']['audiences'], 2)

    def test_legacy_added_rows_are_recovered_without_mutation(self):
        _, report = domain.import_rows(domain.empty_state(), [row()])
        original = deepcopy(report)
        result = public_history.summaries([report])[0]
        self.assertEqual((result['projects'], result['audiences']), (1, 1))
        self.assertEqual(report, original)

    def test_legacy_duplicate_does_not_hide_known_period(self):
        _, report = domain.import_rows(domain.empty_state(), [row(), row()])
        summary = public_history.summaries([report])[0]
        self.assertEqual((summary['projects'],summary['audiences']),(1,1))
        self.assertEqual(summary['start'],report['rows'][0]['data']['date'])
        self.assertEqual(summary['start'],summary['end'])

    def test_unknown_legacy_prefix_stays_unknown(self):
        _, report = domain.import_rows(domain.empty_state(), [row()])
        report['rows'][0]['status'] = 'unchanged'
        result = public_history.summaries([{}, report])
        self.assertIsNone(result[0]['projects'])
        self.assertIsNone(result[1]['audiences'])
        self.assertIsNone(result[1]['start'])

    def test_public_projection_contains_no_private_fields(self):
        _, report = imported([row()])
        summary = public_history.summaries([report])[0]
        self.assertEqual(set(summary), {'visible', 'start', 'end', 'projects', 'audiences'})
        self.assertNotIn('PN1', str(summary))


if __name__ == '__main__':
    unittest.main()
