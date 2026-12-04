"""Public updates, research archive and private owner CRM."""

from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import db
from bot.main import CURRENT_AUDIENCE_FINDING_SQL
from web import history, pages
from web.crm import routes as crm_routes
from web import search as crm_search
from crm import search as search_engine

SERVICE = 'web'


def render(conn, before=None, fragment=False):
    return pages.home(history.updates(conn,before),fragment)


class Handler(BaseHTTPRequestHandler):
    def respond(self, body, status=200, content_type='text/html; charset=utf-8'):
        data=body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','same-origin')
        self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if crm_routes(self): return
        parsed=urlsplit(self.path)
        path=parsed.path
        if path=='/site.js':
            self.respond(Path(__file__).with_name('site.js').read_text(encoding='utf-8'),content_type='text/javascript; charset=utf-8')
            return
        if path == '/crm-search':
            self.respond(crm_search.search_page())
            return
        if path == '/calculate-ir':
            self.respond(pages.future(path))
            return
        if path not in ('/','/research','/health'):
            self.respond(pages.error_page(404),404)
            return
        try:
            query=parse_qs(parsed.query)
            if path=='/':
                before=date.fromisoformat(query['before'][0]) if 'before' in query else None
                fragment=query.get('fragment')==['1']
            elif path=='/research':
                page=int(query.get('page',['1'])[0])
                if not 1<=page<=1000000: raise ValueError('invalid page')
        except (ValueError,TypeError):
            self.respond('Неверные параметры страницы',400)
            return
        try:
            with db.connect() as conn:
                if path=='/health':
                    conn.execute('SELECT 1')
                    self.respond('ok',content_type='text/plain; charset=utf-8')
                    return
                body=render(conn,before,fragment) if path=='/' else pages.archive(history.research(conn,page))
            self.respond(body)
        except Exception as error:
            db.log(SERVICE,f'страница {path} недоступна: {error}')
            self.respond(pages.error_page(503),503)

    def do_POST(self):
        if urlsplit(self.path).path == '/crm-search':
            crm_search.post(self)
            return
        if not crm_routes(self): self.send_error(404)

    def log_message(self,fmt,*args):
        db.log(SERVICE,fmt % args)


def main():
    with db.connect() as conn: db.init_schema(conn)
    stop = threading.Event()
    threading.Thread(target=search_engine.index_loop,args=(stop,),daemon=True,name='crm-index').start()
    port=int(os.environ.get('PORT',8000))
    db.log(SERVICE,f'страница открыта на порту {port}')
    try:
        ThreadingHTTPServer(('0.0.0.0',port),Handler).serve_forever()
    finally:
        stop.set()


if __name__=='__main__': main()
