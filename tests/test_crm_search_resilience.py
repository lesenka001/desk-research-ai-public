"""SPEC009: validate every item, resolve project groups, normalize query once."""
from copy import deepcopy
from itertools import permutations
import os
import time
import unittest
from unittest.mock import patch

from crm import search as s
from tests.test_crm_search import group_set, prepared, query_answer, match


class SearchResilienceTests(unittest.TestCase):
    def candidates(self):
        first,other=group_set()
        second=deepcopy(first)
        second.update(id='second',date='2026-12-12',mean=73,n=321,
                      descriptions=['Покупатели новых авто'])
        second['rows']=[dict(second['rows'][0],audience='Покупатели новых авто',pn='PN999999')]
        return {'0':first,'1':second,'2':other}

    def test_both_ranking_stages_keep_best_group_and_independent_project(self):
        candidates=self.candidates()
        for final in (False,True):
            with self.subTest(final=final),patch.object(s,'chat',return_value={
                    'matches':[match('0',80),match('1',95),match('2',70)],
                    'behavior_specified':True}):
                result,_=s.rank('Покупатели новых авто',
                               [{'id':k} for k in candidates],candidates,
                               time.monotonic()+5,5,final)
            self.assertEqual([m['id'] for m in result],['1','2'])

    def test_ties_and_threshold_are_order_independent(self):
        candidates=self.candidates()
        for scores,dates,expected in (
            ((95,90,39),('2026-01-01','2026-12-12'),['0']),
            ((90,90,40),('2026-01-01','2026-12-12'),['1','2']),
            ((90,90,40),('2026-12-12','2026-12-12'),['0','2'])):
            candidates['0']['date'],candidates['1']['date']=dates
            for items in permutations([match(str(i),v) for i,v in enumerate(scores)]):
                result=s.validate_matches({'matches':list(items)},candidates,5,True)
                self.assertEqual([m['id'] for m in result],expected)

    def test_invalid_duplicate_project_item_is_never_hidden(self):
        candidates=self.candidates()
        for bad in (match('missing'),match('0'),match('1',score=True),
                    match('1',index=-1),dict(match('1',score=20),reason=None)):
            with self.subTest(bad=bad),self.assertRaises(s.SearchError):
                s.validate_matches({'matches':[match('0',100),bad]},candidates,5,True)
        with self.assertRaises(s.SearchError):
            s.validate_matches({'matches':[match('0'),match('1')]},candidates,1,True)

    def test_search_preserves_selected_group_facts_and_explanation(self):
        groups=list(self.candidates().values())
        responses=[query_answer(),
                   {'matches':[match('0',80),match('1',95),match('2',70)],'behavior_specified':True},
                   {'matches':[dict(match('1',95),reason='Новые авто'),match('2',70)],'behavior_specified':True}]
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'),prepared(groups), \
             patch.object(s,'chat',side_effect=responses) as api:
            result=s.search('Покупатели новых авто')
        chosen=result['results'][0]
        self.assertEqual((chosen['id'],chosen['mean'],chosen['n']),('second',73,321))
        self.assertEqual(chosen['matched_pn'],'PN999999')
        self.assertEqual(chosen['matched_description'],'Покупатели новых авто')
        self.assertEqual(chosen['reason'],'Новые авто')
        self.assertEqual(chosen['rows'],groups[1]['rows'])
        self.assertEqual(len(result['results']),2)
        self.assertEqual(api.call_count,3)

    def test_whitespace_variants_reach_all_stages_including_expansion(self):
        expected='Не покупали авто; планируют через 6–12 месяцев, 25–45 лет.'
        for separator in (' ', '\n', '\r\n', '\t', '  ', '\u00a0'):
            query='  '+separator.join(expected.split(' '))+'  '
            groups=group_set()
            info=dict(revision=1,total=len(groups),enriched=0)
            with self.subTest(separator=repr(separator)), \
                 patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'),prepared(groups), \
                 patch.object(s.index,'candidates',side_effect=[(info,[]),(info,groups)]) as sql, \
                 patch.object(s,'chat',side_effect=lambda _,payload,*args,**kwargs:
                              {'matches':[match()],'behavior_specified':True}
                              if 'candidates' in payload else query_answer()) as api:
                s.search(query)
            self.assertEqual(api.call_count,4)
            self.assertTrue(all(c.args[1]['query']==expected for c in api.call_args_list))
            self.assertEqual([c.args[1] for c in sql.call_args_list],[expected,expected])

    def test_query_limits_apply_before_and_after_normalization(self):
        for query in (None,123,'', ' '*4000,'x'*9,'x'*4001,'x'*10+' '*3991,'a'+(' '*20)+'b'):
            with self.subTest(query=repr(query)[:40]),patch.object(s.index,'read_status') as db, \
                 self.assertRaises(s.SearchError) as error:
                s.search(query)
            self.assertEqual(error.exception.status,400)
            db.assert_not_called()
        for query in ('x'*10,'x'*4000):
            with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'),prepared([]):
                self.assertTrue(s.search(query)['empty'])
