from contextlib import nullcontext
from datetime import date
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import threading
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup
from web import history, pages
from web.main import Handler


class PublicWebTests(unittest.TestCase):
    def setUp(self):
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
    def get(self,path):
        conn=HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        conn.request('GET',path)
        response=conn.getresponse()
        result=response.status,dict(response.getheaders()),response.read().decode()
        conn.close()
        return result

    def test_future_pages_work_without_database_or_form(self):
        with patch('web.main.db.connect') as connect:
            for path in ('/calculate-ir','/crm-search'):
                status,headers,body=self.get(path)
                self.assertEqual(status,200)
                soup=BeautifulSoup(body,'html.parser')
                self.assertEqual(len(soup.select('.site-nav a')),5)
                self.assertIsNone(soup.find('form'))
                self.assertIn('Функция готовится',body)
                self.assertIn('script-src',headers['Content-Security-Policy'])
            connect.assert_not_called()

    def test_unknown_and_invalid_parameters_do_not_open_database(self):
        with patch('web.main.db.connect') as connect:
            for path,status in [('/missing',404),('/research?page=-1',400),
                                ('/?before=garbage',400),('/research?page=x',400)]:
                self.assertEqual(self.get(path)[0],status)
            connect.assert_not_called()

    def test_home_fragment_and_next_page(self):
        data=dict(days=[dict(date=date(2026,12,2),crm=[dict(start='2026-09-01',end='2026-10-31',projects=100,audiences=70)],
                              materials=[],count=0,topics=[])],next_before='2026-12-02')
        with patch('web.main.db.connect',return_value=nullcontext(object())), patch.object(history,'updates',return_value=data) as updates:
            status,_,body=self.get('/')
            self.assertEqual(status,200)
            soup=BeautifulSoup(body,'html.parser')
            self.assertEqual(soup.select_one('.ir-action')['href'],'/calculate-ir')
            self.assertIn('100',soup.select_one('.event-counts').get_text())
            self.assertNotIn('collector:',body)
            self.assertIn('data-more',body)
            status,_,fragment=self.get('/?before=2026-12-02&fragment=1')
            self.assertEqual(status,200)
            self.assertNotIn('<html',fragment)
            self.assertIn('history-days',fragment)
            self.assertEqual(updates.call_args.args[1],date(2026,12,2))

    def test_database_failure_is_not_an_empty_history(self):
        with patch('web.main.db.connect',side_effect=RuntimeError('test failure')):
            status,_,body=self.get('/')
        self.assertEqual(status,503)
        self.assertIn('временно недоступна',body)
        self.assertNotIn('Пополнений пока нет',body)

    def test_script_content_type_and_no_store(self):
        status,headers,body=self.get('/site.js')
        self.assertEqual(status,200)
        self.assertIn('text/javascript',headers['Content-Type'])
        self.assertIn('no-store',headers['Cache-Control'])
        self.assertIn('DOMParser',body)

    def test_crm_counts_have_readable_russian_labels(self):
        summary=dict(start='2026-11-01',end='2026-11-01',projects=1,audiences=2)
        text=BeautifulSoup(pages.crm_card(summary),'html.parser').get_text(' ',strip=True)
        self.assertIn('1 новый проект',text)
        self.assertIn('2 новые ЦА',text)
        summary.update(projects=11,audiences=None)
        text=BeautifulSoup(pages.crm_card(summary),'html.parser').get_text(' ',strip=True)
        self.assertIn('11 новых проектов',text)
        self.assertIn('нет данных',text)

    def test_nested_disclosures_and_escaping(self):
        material=dict(title='<script>bad</script>',source='ФОМ',url='javascript:alert(1)',published_at=None,
                      findings=[dict(block_title='Покупки',block_index=1,value='38%',summary='<img src=x>',
                                     audience='Россияне',percent_base='Взрослые',evidence='<script>quote</script>')])
        data=dict(days=[dict(date=date(2026,12,2),crm=[],materials=[material],count=1,topics=['<b>Тема</b>'])],next_before=None)
        soup=BeautifulSoup(pages.home(data),'html.parser')
        self.assertEqual(len(soup.select('.search-event details.quote')),1)
        self.assertIsNone(soup.find('img'))
        self.assertEqual(len(soup.find_all('script')),1) # only the known site script
        self.assertNotIn('javascript:',str(soup))
        self.assertIn('<script>quote</script>',soup.select_one('blockquote').get_text())


if __name__=='__main__': unittest.main()
