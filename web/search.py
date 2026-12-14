"""Employee search: factual cards, bounded public POST, no owner mutations."""

from collections import OrderedDict
import json
import threading
import time
from urllib.parse import parse_qs, urlsplit

from crm import search as engine
from web.layout import page
from web.pages import esc, date_label, quantity_label

ACTIVE = threading.BoundedSemaphore(2)
RATE_LOCK = threading.Lock()
ATTEMPTS = OrderedDict()


def percent(value):
    return f'{value:.2f}'.rstrip('0').rstrip('.').replace('.', ',')+'%'


def copy_number(value, label):
    value = str(value).strip()
    return (f'<button type="button" class="search-copy" data-copy="{esc(value)}" '
            f'title="Скопировать {esc(label)}" aria-label="Скопировать {esc(label)} {esc(value)}">'
            f'{esc(value)}</button>')


def result_card(g, position):
    tracker = g['project_type'] == 'трекер'
    caption = (f'Средний IR за {g["count"]} '
               + quantity_label(g['count'], ('волну', 'волны', 'волн'))) if tracker else 'Фактический IR'
    interval = (f'<p class="ir-interval">Диапазон IR<br><b>{percent(g["low"])} — {percent(g["high"])}</b></p>') if tracker else ''
    sizes = [r['n'] for r in g['rows']]
    sample = f'{min(sizes)} — {max(sizes)}' if tracker and min(sizes) != max(sizes) else str(g['n'])
    label = f'<p class="search-group-label">{esc(g["label"])}</p>' if g.get('label') else ''
    descriptions = ''.join(f'<p>{esc(d)}</p>' for d in g['descriptions'])
    rows = ''.join(f'<tr><td>{copy_number(r["pn"], "PN")}</td><td>{date_label(r["date"])}</td>'
                   f'<td>{r["n"]}</td><td>{percent(r["ir"])}</td></tr>' for r in g['rows'])
    details = (f'<details class="search-waves"><summary>Волны и описания ЦА ({g["count"]})</summary>'
               f'<div class="search-descriptions">{descriptions}</div><div class="search-table-wrap">'
               '<table><thead><tr><th>PN</th><th>Завершение поля</th><th>N</th><th>IR</th></tr></thead>'
               f'<tbody>{rows}</tbody></table></div>'
               f'<p class="muted">Всего известных волн проекта: {g["known_count"]}.</p></details>') if tracker else ''
    return (f'<article class="search-result"><div class="search-ir"><span class="search-kicker">Достижимость · IR</span>'
            f'<strong>{percent(g["mean"])}</strong><span>{caption}</span>{interval}</div>'
            '<div class="search-result-content"><div class="search-result-heading">'
            f'<span class="search-position">{position:02d}</span>'
            f'<h2><span class="search-aorg-label">аорг</span> {copy_number(g["aorg"], "аорг")}</h2>'
            f'<span class="search-pn"><span>{"PN последней волны" if tracker else "PN"}</span>'
            f'<b>{copy_number(g["latest"], "PN")}</b></span>'
            f'<span class="search-type">{esc(g["project_type"])}</span></div>'
            f'<div class="search-facts"><span>Поле закрыто <b>{date_label(g["date"])}</b></span>'
            f'<span>Выборка N <b>{sample}</b></span></div>'
            f'{label}<p class="search-audience">{esc(g["matched_description"])}</p>'
            + (f'<p class="search-source">Описание из {copy_number(g["matched_pn"], "PN")}</p>' if g['matched_pn'] != g['latest'] else '')
            + f'<div class="search-explanation"><p><b>Почему похож</b> {esc(g["reason"])}</p>'
            f'<p><b>Что отличается</b> {esc(g["differences"])}</p></div>{details}</div></article>')


def results_html(result):
    warning = ('<p class="search-notice">В запросе не указано потребительское поведение; '
               'результаты подобраны по остальным признакам.</p>') if result.get('behavior_specified') is False else ''
    enrichment=result.get('enrichment',{})
    if enrichment.get('enriched',0)<enrichment.get('total',0):
        warning += (f'<p class="search-footnote">Смысловая разметка: {enrichment["enriched"]} '
                    f'из {enrichment["total"]}. Поиск включает всю принятую базу.</p>')
    if result['empty']:
        return '<div class="search-notice">В CRM пока нет принятых проектов для поиска.</div>'
    if not result['results']:
        return (warning+'<div class="search-notice"><h2>Похожие проекты не найдены</h2>'
                '<p>Попробуйте описать основное потребительское поведение или более широкую категорию.</p></div>')
    return (warning+'<div class="search-results-heading"><h2>Наиболее близкие проекты</h2>'
            '<span>По сходству ЦА</span></div>'
            + ''.join(result_card(g,i) for i,g in enumerate(result['results'],1))
            + '<p class="search-footnote">IR относится к историческим проектам. '
              'Это ориентир по похожим аудиториям, а не прогноз для нового запроса.</p>')


def search_page():
    body = '<div class="page-intro"><h1>Поиск проектов с похожей ЦА</h1></div>'
    body += ('<form id="crm-search-form" class="search-form" method="post" action="/crm-search">'
             '<label for="audience-query">Введите описание ЦА</label>'
             '<textarea id="audience-query" name="query" minlength="10" maxlength="4000" rows="3" required '
             'placeholder="Например: покупатели зернового кофе, которые готовят его дома несколько раз в неделю"></textarea>'
             '<div class="search-form-bottom">'
             '<button type="submit">Найти похожие проекты <span aria-hidden="true">↗</span></button>'
             '<button type="button" id="clear-audience" class="search-clear">Очистить</button></div></form>'
             '<p id="search-status" role="status" aria-live="polite"></p>'
             '<p id="copy-status" role="status" aria-live="polite" aria-atomic="true"></p>'
             '<section id="crm-search-results" aria-label="Результаты поиска" tabindex="-1"></section>')
    return page('Поиск ЦА в CRM', body, '/crm-search', scripts=True)


def admit(address):
    now = time.monotonic()
    with RATE_LOCK:
        expired = [key for key,(start,_) in ATTEMPTS.items() if now-start >= 60]
        for key in expired:
            del ATTEMPTS[key]
        start,count = ATTEMPTS.get(address,(now,0))
        if count >= 12:
            raise engine.SearchError('Слишком много запросов. Повторите через минуту.',429)
        if address not in ATTEMPTS and len(ATTEMPTS) >= 2048:
            raise engine.SearchError('Поиск сейчас занят. Повторите позже.',429)
        ATTEMPTS[address] = (start,count+1)


def post(handler):
    acquired = False
    handler.close_connection = True
    try:
        # Drain a bounded form before rejecting: Windows otherwise may reset the
        # connection before the browser can receive the JSON error.
        length = handler.headers.get('Content-Length','')
        if not length.isdigit() or not 0 < int(length) <= 20000:
            raise engine.SearchError('Некорректный размер запроса.',400)
        handler.connection.settimeout(5)
        raw = handler.rfile.read(int(length))
        if len(raw) != int(length):
            raise engine.SearchError('Запрос передан не полностью.',400)
        origin = handler.headers.get('Origin')
        if (not origin or urlsplit(origin).scheme not in ('http','https')
                or urlsplit(origin).netloc != handler.headers.get('Host')
                or handler.headers.get('Sec-Fetch-Site') == 'cross-site'):
            raise engine.SearchError('Запрос с другого сайта отклонен.',403)
        admit(handler.client_address[0])
        if handler.headers.get('Content-Type','').split(';')[0] != 'application/x-www-form-urlencoded':
            raise engine.SearchError('Некорректная форма поиска.',400)
        fields = parse_qs(raw.decode('utf-8'), max_num_fields=2)
        if set(fields) != {'query'} or len(fields['query']) != 1:
            raise engine.SearchError('Некорректная форма поиска.',400)
        acquired = ACTIVE.acquire(blocking=False)
        if not acquired:
            raise engine.SearchError('Поиск сейчас занят. Повторите немного позже.',429)
        result = engine.search(fields['query'][0])
        payload, status = {'html': results_html(result)},200
    except engine.SearchError as error:
        payload,status = {'error': str(error)},error.status
    except (ValueError,UnicodeError,TimeoutError):
        payload,status = {'error':'Некорректный или незавершенный запрос.'},400
    except Exception:
        payload,status = {'error':'Поиск временно недоступен. Повторите позже.'},503
    finally:
        if acquired:
            ACTIVE.release()
    try:
        handler.respond(json.dumps(payload,ensure_ascii=False),status,'application/json; charset=utf-8')
    except (BrokenPipeError, ConnectionResetError):
        pass
