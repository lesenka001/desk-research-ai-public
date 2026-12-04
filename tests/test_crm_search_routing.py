import time
import unittest
from unittest.mock import Mock,patch

from crm import search_routing as routing,search_index as index


def route(**extra):
    return dict(domains=['food'],actions=['purchase'],terms=['кофе'],summary='Покупают кофе',**extra)


class RoutingTests(unittest.TestCase):
    def test_multiple_tags_and_strict_dictionary(self):
        value=route();value['domains']=['food','delivery','food']
        self.assertEqual(routing.metadata(value)['domains'],['food','delivery'])
        for invalid in (['unknown'],['food']*5,'food'):
            with self.assertRaises(ValueError):routing.metadata(dict(value,domains=invalid))

    def test_query_expands_terms_without_generating_sql(self):
        api=Mock(return_value=dict(route(),primary_terms=['кофе'],behavior_specified=True))
        result=routing.query_route('Готовят эспрессо дома',api,time.monotonic()+5)
        self.assertEqual(result['primary_terms'],['кофе'])
        self.assertIn('Готовят эспрессо дома',api.call_args.args[1]['query'])
        self.assertNotIn('SQL',api.call_args.args[1])

    def test_ids_map_correctly_and_unknown_is_rejected(self):
        api=Mock(return_value={'routes':[dict(route(),id='1'),dict(route(),id='0')]})
        part=[dict(id='hashA',descriptions=['Кофе']),dict(id='hashB',descriptions=['Чай'])]
        self.assertEqual(set(routing.classify(part,api)),{'hashA','hashB'})
        api.return_value={'routes':[dict(route(),id='0'),dict(route(),id='0')]}
        with self.assertRaises(ValueError):routing.classify(part,api)

    def test_failed_enrichment_does_not_delete_or_hide_source(self):
        api=Mock(return_value={'routes':[dict(route(),id='bad')]})
        with patch.object(index,'save_route') as save:
            self.assertEqual(routing.enrich([dict(id='key',descriptions=['ЦА'])],api,Mock()),1)
        save.assert_not_called()

    def test_pool_reserves_diversity_and_bounds(self):
        pools=[[(str(i),'global'+str(i),1) for i in range(120)],
               [('r'+str(i),'route'+str(i),1) for i in range(120)],
               [('e'+str(i),'expanded'+str(i),1) for i in range(120)]]
        keys=index.merge_pools(pools)
        self.assertEqual(len(keys),60)
        self.assertEqual(sum(k.startswith('r') for k in keys),10)
        self.assertEqual(sum(k.startswith('e') for k in keys),10)

    def test_tracker_groups_do_not_consume_all_project_slots(self):
        pools=[[('a','tracker',9),('b','tracker',8),('c','other',7)],[],[]]
        self.assertEqual(set(index.merge_pools(pools)),{'a','b','c'})
