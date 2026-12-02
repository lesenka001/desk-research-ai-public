"""Render only the public projections, never raw CRM reports."""

from datetime import date
from html import escape
from urllib.parse import urlsplit

from web.layout import page

MONTHS = ('января','февраля','марта','апреля','мая','июня','июля','августа',
          'сентября','октября','ноября','декабря')


def esc(value):
    return escape(str(value if value is not None else ''), quote=True)


def date_label(value, year=True):
    if not value:
        return 'нет данных'
    if isinstance(value,str): value = date.fromisoformat(value)
    return f'{value.day} {MONTHS[value.month-1]}' + (f' {value.year}' if year else '')


def source_link(url, title):
    try:
        parsed = urlsplit(url or '')
        safe = parsed.scheme in ('http','https') and bool(parsed.netloc)
    except ValueError:
        safe = False
    return (f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(title)} ↗</a>'
            if safe else esc(title))


def material_card(material):
    published = date_label(material['published_at']) if material.get('published_at') else 'Дата публикации не указана'
    result = ('<article class="material"><h3 class="material-heading">'
              + source_link(material['url'],material['title']) + '</h3>'
              f'<div class="material-meta"><span>{esc(material["source"])}</span>'
              f'<span>{published}</span></div>')
    block = object()
    for item in material['findings']:
        current = (item.get('block_index'),item.get('block_title'))
        if current != block and item.get('block_title'):
            result += f'<div class="block-title">{esc(item["block_title"])}</div>'
        block = current
        quote = esc(item.get('evidence') or 'Цитата не сохранена')
        audience = esc(item.get('audience') or 'не указана')
        base = esc(item.get('percent_base') or 'не указана')
        result += (f'<div class="finding"><div class="finding-value">{esc(item.get("value"))}</div>'
                   f'<div><p>{esc(item.get("summary"))}</p>'
                   f'<p class="finding-base">Аудитория: {audience}<br>База: {base}</p>'
                   '<details class="quote"><summary>Цитата из источника</summary>'
                   f'<blockquote>{quote}</blockquote></details></div></div>')
    return result + '</article>'


def intro(title, lead, note=''):
    return ('<div class="page-intro"><div><p class="site-kicker">Данные и обновления</p>'
            f'<h1>{title}</h1><p class="site-lead">{lead}</p></div>'
            + (f'<div class="intro-note">{note}</div>' if note else '') + '</div>')


def quantity_label(value, forms):
    if value is None: return forms[2]
    if 11 <= value % 100 <= 14: return forms[2]
    return forms[0] if value % 10 == 1 else forms[1] if value % 10 in (2,3,4) else forms[2]


def crm_card(summary):
    start,end = summary['start'],summary['end']
    period = date_label(start) if start == end else f'{date_label(start)} — {date_label(end)}'
    counts = ''.join('<div><strong>' + esc(summary[key] if summary[key] is not None else 'нет данных')
                     + '</strong> <span>' + quantity_label(summary[key],forms) + '</span></div>'
                     for key,forms in [('projects',('новый проект','новых проекта','новых проектов')),
                                       ('audiences',('новая ЦА','новые ЦА','новых ЦА'))])
    return ('<article class="event"><div class="event-label"><span class="event-dot"></span>'
            'База проектов · CRM</div><h3>Загружена база проектов</h3>'
            f'<p class="event-period">Период завершения проектов: {period}</p>'
            f'<div class="event-counts">{counts}</div></article>')


def day_card(day):
    stamp = day['date']
    result = (f'<section class="update-day" id="day-{stamp.isoformat()}">'
              f'<h2>{date_label(stamp,False)} <span class="day-year">{stamp.year}</span></h2>'
              '<div class="day-events">')
    result += ''.join(crm_card(s) for s in day['crm'])
    if day['count']:
        result += ('<details class="event search-event"><summary class="search-summary">'
                   '<div class="event-label"><span class="event-dot research"></span>'
                   'Открытые исследования</div>'
                   f'<div class="search-summary-title">Новых находок: {day["count"]}</div>'
                   f'<div class="topics">Темы: {esc(" · ".join(day["topics"]))}</div>'
                   '<span class="expand-hint">Посмотреть находки</span></summary>'
                   + ''.join(material_card(m) for m in day['materials']) + '</details>')
    return result + '</div></section>'


def home(data, fragment=False):
    content = '<div id="history-days">' + ''.join(day_card(d) for d in data['days']) + '</div>'
    if not data['days']:
        content += '<p class="site-empty">Пополнений пока нет.</p>'
    more = (f'<a class="more-link" data-more href="/?before={esc(data["next_before"])}">Показать еще</a>'
            if data['next_before'] else '')
    content += f'<div class="more-row" id="history-more" aria-live="polite">{more}</div>'
    if fragment: return content
    return page('История пополнений', intro('История пополнений',
                'Новые проекты из CRM и находки из открытых исследований — в одной истории.',
                'Даты обновлений<br>по московскому времени') + content, scripts=True)


def archive(data):
    body = intro('Исследования и находки', 'Проверяемые доли аудиторий. У каждой находки — база, цитата и первоисточник.')
    body += '<div class="archive-list">' + ''.join(material_card(m) for m in data['materials']) + '</div>'
    if not data['materials']: body += '<p class="site-empty">Находок пока нет.</p>'
    number = data['page']
    body += '<div class="archive-pagination">'
    body += f'<a class="site-button" href="/research?page={number-1}">← Назад</a>' if number>1 else '<span></span>'
    body += f'<span class="page-number">Страница {number}</span>'
    body += f'<a class="site-button" href="/research?page={number+1}">Далее →</a>' if data['has_more'] else '<span></span>'
    return page('Исследования и находки',body+'</div>','/research')


def future(path):
    title,lead = (('Рассчитать IR','Опишите целевую аудиторию и получите обоснованную оценку IR с источниками и похожими проектами.')
                  if path=='/calculate-ir' else ('Поиск ЦА в CRM','Находите завершенные проекты с наиболее похожей целевой аудиторией и проверяйте основания сходства.'))
    body = ('<section class="coming-soon"><span class="coming-label">Функция готовится</span>'
            f'<h1>{title}</h1><p class="site-lead">{lead}</p>'
            '<a class="site-button" href="/">К истории пополнений →</a></section>')
    return page(title,body,path)


def error_page(status):
    title='Страница не найдена' if status==404 else 'История временно недоступна'
    return page(title,'<section class="coming-soon"><p class="site-kicker">'+str(status)+'</p>'
                f'<h1>{title}</h1><p class="site-lead">'
                + ('Проверьте адрес страницы.' if status==404 else 'Не удалось получить данные. Попробуйте обновить страницу позже.')
                + '</p><a class="site-button" href="/">К истории пополнений</a></section>')
