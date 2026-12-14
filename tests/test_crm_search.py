import os
import time
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from contextlib import contextmanager,ExitStack

from crm import domain, search_data as data, search as s
from tests.test_crm_domain import row


def group_set():
    state,_=domain.import_rows(domain.empty_state(), [row(),row(2,aorg='200',audience='Покупатели кофе')])
    return data.project_groups(state)


def match(key='0', score=90, index=0):
    return dict(id=key,score=score,reason='Одинаковое поведение',differences='Возраст отличается',description_index=index)


def query_answer(behavior=True):
    return dict(domains=['food'],actions=['purchase'],terms=['кофе'],primary_terms=['кофе'],
                summary='Покупатели кофе',behavior_specified=behavior)


@contextmanager
def prepared(groups,newer=None):
    info=dict(revision=1,total=len(groups),enriched=0)
    with ExitStack() as stack:
        stack.enter_context(patch.object(s.index,'read_status',return_value=info))
        stack.enter_context(patch.object(s.index,'candidates',return_value=(info,groups)))
        stack.enter_context(patch.object(s.index,'facts',return_value=({g['id']:g for g in (newer if newer is not None else groups)},info)))
        stack.enter_context(patch.object(data,'read_groups',side_effect=AssertionError('Search must not read the full CRM')))
        yield


class SearchTests(unittest.TestCase):
    def test_long_conditions_are_regenerated_from_source_with_feedback(self):
        part=[dict(id='a'*64,descriptions=['Покупатели кофе, ограничения в исходном тексте'])]
        invalid={'profiles':[dict(id='0',behavior='Покупают кофе',conditions='x'*141)]}
        valid={'profiles':[dict(id='0',behavior='Покупают кофе',conditions='Москва, 25–55 лет')]}
        with patch.object(s,'chat',side_effect=[invalid,valid]) as api,patch.object(data,'save_profile') as save:
            self.assertEqual(s.prepare_part(part),0)
        self.assertEqual(api.call_count,2)
        self.assertIn('Предыдущая попытка отклонена: поле conditions',api.call_args.args[0])
        self.assertEqual(api.call_args.args[1]['audiences'][0]['descriptions'],part[0]['descriptions'])
        save.assert_called_once_with('a'*64,dict(behavior='Покупают кофе',conditions='Москва, 25–55 лет'))

    def test_invalid_conditions_type_uses_correction_and_never_gets_stringified(self):
        part=[dict(id='a',descriptions=['Кофе'])]
        invalid={'profiles':[dict(id='0',behavior='Кофе',conditions=['Москва'])]}
        valid={'profiles':[dict(id='0',behavior='Кофе',conditions='Москва')]}
        with patch.object(s,'chat',side_effect=[invalid,valid]),patch.object(data,'save_profile') as save:
            self.assertEqual(s.prepare_part(part),0)
        self.assertEqual(save.call_args.args[1]['conditions'],'Москва')

    def test_persistent_long_conditions_are_not_truncated_or_saved(self):
        part=[dict(id='a',descriptions=['Кофе'])]
        invalid={'profiles':[dict(id='0',behavior='Кофе',conditions='x'*141)]}
        with patch.object(s,'chat',return_value=invalid) as api,patch.object(data,'save_profile') as save,patch.object(s.db,'log'):
            self.assertEqual(s.prepare_part(part),1)
        self.assertEqual(api.call_count,3)
        save.assert_not_called()

    def test_profile_length_counts_trimmed_string_and_preserves_meaning(self):
        answer={'profiles':[dict(id='0',behavior=' Кофе ',conditions=' '+('x'*140)+' ')]}
        with patch.object(s,'chat',return_value=answer):
            result=s.profile_batch([dict(id='a',descriptions=['Кофе'])])
        self.assertEqual(len(result['a']['conditions']),140)
        self.assertEqual(result['a']['behavior'],'Кофе')

    def test_profile_wire_ids_are_short_and_result_maps_back_by_id(self):
        part=[dict(id='a'*64,descriptions=['Кофе']),dict(id='b'*64,descriptions=['Чай'])]
        answer={'profiles':[dict(id='1',behavior='Чай',conditions=''),dict(id='0',behavior='Кофе',conditions='')]}
        with patch.object(s,'chat',return_value=answer) as api:
            result=s.profile_batch(part)
        self.assertEqual([p['id'] for p in api.call_args.args[1]['audiences']],['0','1'])
        self.assertEqual(result['a'*64]['behavior'],'Кофе')
        self.assertEqual(result['b'*64]['behavior'],'Чай')

    def test_corrupt_batch_retries_smaller_without_trusting_wrong_ids(self):
        part=[dict(id='a'*64,descriptions=['Кофе']),dict(id='b'*64,descriptions=['Чай'])]
        def api(_,payload,*args):
            items=payload['audiences']
            if len(items)>1:
                return {'profiles':[dict(id='0',behavior='wrong',conditions='') for _ in items]}
            return {'profiles':[dict(id='0',behavior=items[0]['descriptions'][0],conditions='')]}
        with patch.object(s,'chat',side_effect=api) as chat,patch.object(data,'save_profile') as save:
            self.assertEqual(s.prepare_part(part),0)
        self.assertEqual(chat.call_count,3)
        self.assertEqual([c.args[0] for c in save.call_args_list],['a'*64,'b'*64])
        self.assertEqual([c.args[1]['behavior'] for c in save.call_args_list],['Кофе','Чай'])

    def test_bad_singleton_is_not_saved_and_does_not_block_next_profile(self):
        part=[dict(id='a'*64,descriptions=['Кофе']),dict(id='b'*64,descriptions=['Чай'])]
        def api(_,payload,*args):
            items=payload['audiences']
            if len(items)>1 or items[0]['descriptions']==['Кофе']:
                return {'profiles':[dict(id='unknown',behavior='BAD',conditions='') for _ in items]}
            return {'profiles':[dict(id='0',behavior='Чай',conditions='')]}
        with patch.object(s,'chat',side_effect=api),patch.object(data,'save_profile') as save,patch.object(s.db,'log') as log:
            self.assertEqual(s.prepare_part(part),1)
        save.assert_called_once_with('b'*64,dict(behavior='Чай',conditions=''))
        self.assertIn('code=profile_identity',log.call_args.args[1])
        self.assertNotIn('Кофе',log.call_args.args[1])

    def test_network_error_does_not_fan_out_into_more_requests(self):
        part=[dict(id='a',descriptions=['Кофе']),dict(id='b',descriptions=['Чай'])]
        with patch.object(s,'chat',side_effect=s.SearchError('API unavailable')) as api, \
             patch.object(data,'save_profile') as save,self.assertRaises(s.SearchError):
            s.prepare_part(part)
        self.assertEqual(api.call_count,1)
        save.assert_not_called()

    def test_invalid_model_answers_are_rejected(self):
        candidates={'0':group_set()[0]}
        for value in ({}, {'matches':[match('unknown')]}, {'matches':[match(),match()]},
                      {'matches':[match(score=True)]}, {'matches':[match(score=float('nan'))]},
                      {'matches':[match(index=-1)]}, {'matches':[match(index=True)]}):
            with self.subTest(value=value), self.assertRaises(s.SearchError):
                s.validate_matches(value,candidates,5)

    def test_no_fillers_and_no_duplicate_tracker(self):
        groups=group_set()
        candidates={'0':groups[0],'1':dict(groups[0],id='other')}
        self.assertEqual(s.validate_matches({'matches':[match(score=20)]},candidates,5),[])
        self.assertEqual([m['id'] for m in s.validate_matches(
            {'matches':[match(),match('1')]},candidates,5,True)], ['0'])

    def test_search_hydrates_actual_ir_and_sends_no_ir_to_model(self):
        groups=group_set()
        newer=[dict(g,mean=77,n=999) for g in groups]
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'), \
             prepared(groups,newer), \
             patch.object(s,'chat',side_effect=lambda _,payload,*args,**kwargs: \
                          {'matches':[match()],'behavior_specified':True} if 'candidates' in payload else query_answer()) as api:
            result=s.search('Люди, покупающие кофе')
        self.assertEqual(result['results'][0]['mean'],77)
        self.assertEqual(result['results'][0]['n'],999)
        for call in api.call_args_list:
            self.assertNotIn('mean',str(call.args[1]))
        self.assertEqual(len(api.call_args_list),3)

    def test_changed_semantics_rejects_old_results(self):
        groups=group_set()
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'), \
             prepared(groups),patch.object(s.index,'facts',side_effect=data.NotReady('Обновилась база')), \
             patch.object(s,'chat',side_effect=lambda _,payload,*args,**kwargs: \
                          {'matches':[match()],'behavior_specified':True} if 'candidates' in payload else query_answer()), \
             self.assertRaises(s.SearchError) as error:
            s.search('Покупатели кофе')
        self.assertEqual(error.exception.status,409)

    def test_incomplete_projection_does_not_call_model(self):
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'), \
             patch.object(s.index,'read_status',side_effect=data.NotReady('Индекс обновляется')), \
             patch.object(s,'chat') as api,self.assertRaises(s.SearchError):
            s.search('Покупатели кофе')
        api.assert_not_called()

    def test_empty_crm_and_invalid_query(self):
        with self.assertRaises(s.SearchError): s.search('')
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'), \
             prepared([]):
            self.assertTrue(s.search('Покупатели кофе')['empty'])

    def test_no_behavior_warning_survives_empty_matches(self):
        groups=group_set()
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'), \
             prepared(groups), \
             patch.object(s,'chat',side_effect=lambda _,payload,*args,**kwargs: \
                          {'matches':[],'behavior_specified':False} if 'candidates' in payload else query_answer(False)):
            self.assertFalse(s.search('Мужчины 25–45 лет')['behavior_specified'])

    def test_batches_cover_every_profile_and_deadline(self):
        items=[{'id':str(i),'text':'a'*100} for i in range(90)]
        batches=s.chunks(items,1000)
        self.assertEqual([i for b in batches for i in b],items)
        with self.assertRaises(s.SearchError):s.chunks([{'text':'a'*1000}],100)
        with self.assertRaises(s.SearchError):s.remaining(time.monotonic()-1)

    def test_existing_but_unseen_id_is_rejected_and_tracker_deduplicated(self):
        groups=group_set()
        candidates={'0':groups[0],'1':groups[1]}
        with patch.object(s,'chat',return_value={'matches':[match('1')],'behavior_specified':True}):
            with self.assertRaises(s.SearchError):
                s.rank('кофе',[{'id':'0'}],candidates,time.monotonic()+2,5)
        # The first pass resolves different groups of one tracker.
        candidates={str(i):dict(groups[0],id=str(i)) for i in range(8)}
        with patch.object(s,'chat',return_value={'matches':[match(str(i)) for i in range(8)],'behavior_specified':True}):
            result,_ = s.rank('кофе',[{'id':str(i)} for i in range(8)],candidates,time.monotonic()+2,8)
            self.assertEqual([m['id'] for m in result], ['0'])

    def test_actual_http_content_length_and_total_deadline(self):
        class API(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                time.sleep(.05)
                body=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}]}).encode()
                self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers()
                self.wfile.write(body)
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),API)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic',OPENWEBUI_BASE_URL=f'http://127.0.0.1:{server.server_port}'):
                self.assertEqual(s.chat('system',{},time.monotonic()+2),{'ok':True})
                with self.assertRaises(s.SearchError):s.chat('system',{},time.monotonic()-1)
        finally:
            server.shutdown();server.server_close();thread.join()
