from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from bs4 import BeautifulSoup
from crm import search as engine
from web import search
from web.main import Handler
from tests.test_crm_search import group_set


class SearchHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join()

    def setUp(self):
        search.ATTEMPTS.clear()

    def request(self, method='POST', body=None, headers=None):
        conn=HTTPConnection(*self.server.server_address,timeout=3)
        host=f'127.0.0.1:{self.server.server_port}'
        headers=headers if headers is not None else {'Origin':'http://'+host,'Content-Type':'application/x-www-form-urlencoded'}
        payload = None if method == 'GET' else (body if body is not None else urlencode({'query':'Покупатели кофе'}))
        conn.request(method,'/crm-search',payload,headers)
        response=conn.getresponse()
        result=response.status,response.read().decode()
        conn.close()
        return result

    def test_get_without_owner_password_and_no_db_read(self):
        with patch('db.connect',side_effect=AssertionError('GET must not initialize CRM')):
            status,body=self.request('GET')
        self.assertEqual(status,200)
        self.assertIn('crm-search-form',body)
        self.assertNotIn('Функция готовится',body)
        self.assertIn('Поиск проектов с похожей ЦА',body)
        self.assertIn('Введите описание ЦА',body)
        self.assertNotIn('До 5 проектов',body)

    def test_tracker_identity_and_sample_range(self):
        group=group_set()[0]
        group.update(project_type='трекер',count=2,mean=25,low=20,high=30,
                     rows=[dict(group['rows'][0],n=100),dict(group['rows'][0],n=350)],
                     matched_pn=group['latest'],matched_description=group['descriptions'][0],
                     reason='Сходство',differences='Различия')
        soup=BeautifulSoup(search.result_card(group,1),'html.parser')
        self.assertIn(group['aorg'],soup.h2.text)
        self.assertNotIn(group['latest'],soup.h2.text)
        self.assertIn('PN последней волны',soup.select_one('.search-pn').text)
        self.assertIn('Средний IR за 2 волны',soup.select_one('.search-ir').text)
        self.assertIn('100 — 350',soup.select_one('.search-facts').text)
        self.assertNotIn('принятые волны ЦА',soup.text)

    def test_post_and_escaping_and_no_owner_auth(self):
        group=group_set()[0]
        result=dict(group,matched_pn=group['latest'],matched_description='<img src=x onerror=alert(1)>',
                    reason='<script>bad</script>',differences='Возраст')
        with patch.object(engine,'search',return_value={'empty':False,'results':[result]}):
            status,body=self.request()
        self.assertEqual(status,200)
        soup=BeautifulSoup(json.loads(body)['html'],'html.parser')
        self.assertIsNone(soup.find('img'))
        self.assertIsNone(soup.find('script'))
        self.assertEqual(soup.select_one('.search-ir strong').text,'20%')

    def test_clear_and_copy_controls_are_accessible_and_exact(self):
        page=BeautifulSoup(search.search_page(),'html.parser')
        clear=page.select_one('#clear-audience')
        self.assertEqual(clear['type'],'button')
        self.assertEqual(clear.text,'Очистить')
        self.assertEqual(len(page.select('.search-form-bottom button')),2)
        self.assertEqual(page.select_one('#copy-status')['role'],'status')
        group=group_set()[0]
        group.update(aorg='00330100',project_type='трекер',matched_pn='PN000123',
                     matched_description='Кофе',reason='Сходство',differences='Возраст',
                     rows=[dict(group['rows'][0],pn='PN000123')])
        soup=BeautifulSoup(search.result_card(group,1),'html.parser')
        for selector,expected in (('h2 button','00330100'),('.search-pn button',group['latest']),
                                  ('.search-source button','PN000123'),
                                  ('.search-waves td button','PN000123')):
            button=soup.select_one(selector)
            self.assertEqual(button['data-copy'],expected)
            self.assertEqual(button.text,expected)
            self.assertEqual(button['type'],'button')
            self.assertIn('Скопировать',button['aria-label'])

    def test_copy_attributes_and_text_are_escaped(self):
        value='PN000123" onclick="evil()<script>bad</script>'
        soup=BeautifulSoup(search.copy_number(value,'PN'),'html.parser')
        self.assertEqual(soup.button['data-copy'],value)
        self.assertEqual(soup.button.text,value)
        self.assertNotIn('onclick',soup.button.attrs)
        self.assertIsNone(soup.script)

    def test_cross_site_or_missing_origin_does_not_call_model(self):
        for headers in ({},{'Origin':'https://evil.example'}):
            with patch.object(engine,'search') as api:
                status,_=self.request(headers=headers)
            self.assertEqual(status,403)
            api.assert_not_called()

    def test_model_error_is_not_zero_matches(self):
        with patch.object(engine,'search',side_effect=engine.SearchError('Тестовый сбой',504)):
            status,body=self.request()
        self.assertEqual(status,504)
        self.assertEqual(json.loads(body)['error'],'Тестовый сбой')
        self.assertNotIn('не найдены',body)

    def test_multiline_form_reaches_real_engine_with_normalized_query(self):
        from tests.test_crm_search import prepared, query_answer, match
        import os
        groups=group_set()
        with patch.dict(os.environ,OPENWEBUI_API_KEY='synthetic'), prepared(groups), \
             patch.object(engine,'chat',side_effect=lambda _,payload,*args,**kwargs:
                          {'matches':[match()],'behavior_specified':True}
                          if 'candidates' in payload else query_answer()) as api:
            status,body=self.request(body=urlencode({'query':'Покупатели\r\n  кофе'}))
        self.assertEqual(status,200)
        self.assertIn('html',json.loads(body))
        self.assertEqual(api.call_count,3)
        self.assertTrue(all(c.args[1]['query']=='Покупатели кофе' for c in api.call_args_list))

    def test_rate_limit(self):
        with patch.object(engine,'search',return_value={'empty':True,'results':[]}):
            for _ in range(12):self.assertEqual(self.request()[0],200)
            self.assertEqual(self.request()[0],429)
