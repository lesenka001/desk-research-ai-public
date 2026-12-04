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

    def test_rate_limit(self):
        with patch.object(engine,'search',return_value={'empty':True,'results':[]}):
            for _ in range(12):self.assertEqual(self.request()[0],200)
            self.assertEqual(self.request()[0],429)
