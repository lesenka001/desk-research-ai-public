from copy import deepcopy
import unittest

from crm import domain, search_data as data
from tests.test_crm_domain import row


class ProjectionTests(unittest.TestCase):
    def test_empty_legacy_base_is_empty_without_initializing_crm(self):
        state={'projects':{},'aliases':{}}
        self.assertEqual(data.project_groups(state),[])
        self.assertEqual(state,{'projects':{},'aliases':{}})
    def test_accepted_tracker_facts_and_separate_audiences(self):
        state, _ = domain.import_rows(domain.empty_state(), [row(1, ir=20), row(2, ir=40, end='2026-12-01')])
        before = deepcopy(state)
        groups = data.project_groups(state)
        self.assertEqual(len(groups), 1)
        g = groups[0]
        self.assertEqual((g['latest'],g['mean'],g['low'],g['high'],g['count']), ('PN2',30,20,40,2))
        self.assertEqual(g['project_type'], 'трекер')
        self.assertEqual(state, before)
        newer = deepcopy(state)
        newer['projects']['PN2']['accepted']['data']['ir'] = 42
        self.assertEqual(data.semantic_revision(groups), data.semantic_revision(data.project_groups(newer)))
        self.assertNotEqual(g['mean'], data.project_groups(newer)[0]['mean'])

    def test_profile_identity_changes_with_text_or_model_not_project(self):
        a, _ = domain.import_rows(domain.empty_state(), [row()])
        b, _ = domain.import_rows(domain.empty_state(), [row(aorg='200')])
        ga,gb = data.project_groups(a)[0],data.project_groups(b)[0]
        self.assertEqual(data.profile_key(ga,'m'), data.profile_key(gb,'m'))
        self.assertNotEqual(ga['id'],gb['id'])
        self.assertNotEqual(data.profile_key(ga,'m'),data.profile_key(ga,'n'))

    def test_pending_and_excluded_do_not_leak(self):
        state, _ = domain.import_rows(domain.empty_state(), [row(),row(2,audience='Другая ЦА'),row(3,ir=0)])
        groups=data.project_groups(state)
        self.assertEqual([r['pn'] for g in groups for r in g['rows']], ['PN1'])
        self.assertEqual(groups[0]['project_type'], 'трекер')

    def test_legacy_snapshot_does_not_mislabel_tracker(self):
        state,_=domain.import_rows(domain.empty_state(),[row(),row(2)])
        legacy={k:state[k] for k in ('projects','aliases')}
        before=deepcopy(legacy)
        with self.assertRaises(data.NotReady):data.project_groups(legacy)
        self.assertEqual(legacy,before)
