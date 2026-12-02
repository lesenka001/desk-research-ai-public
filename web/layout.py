"""Shared site shell; no network fonts or frontend dependencies."""

from html import escape
from pathlib import Path

CSS = Path(__file__).with_name('site.css').read_text(encoding='utf-8')


def navigation(active='/', actions=''):
    def link(path, label, cls=''):
        current = ' aria-current="page"' if path == active else ''
        return f'<a href="{path}" class="{cls}"{current}>{label}</a>'
    return ('<header class="site-header"><div class="site-brand-row">'
            '<a class="site-brand" href="/"><span aria-hidden="true">↗</span>Навигатор IR</a>'
            '<span class="site-descriptor">Данные для исследования аудиторий</span>'
            f'{actions}</div><nav class="site-nav" aria-label="Основная навигация">'
            '<div class="site-nav-group">' + link('/', 'Обновления')
            + link('/crm-search', 'Поиск ЦА в CRM') + '</div>'
            + link('/calculate-ir', 'Рассчитать IR <span aria-hidden="true">↗</span>', 'ir-action')
            + '<div class="site-nav-group">' + link('/research', 'Исследования и находки')
            + link('/crm', 'База проектов') + '</div></nav></header>')


def page(title, body, active='/', scripts=False):
    script = '<script src="/site.js" defer></script>' if scripts else ''
    return ('<!doctype html><html lang="ru"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(title)} · Навигатор IR</title><style>{CSS}</style>{script}'
            '</head><body class="public-site">' + navigation(active)
            + f'<main class="site-main">{body}</main>'
            '<footer class="site-footer"><span>Навигатор достижимости ЦА</span>'
            '<span>История проектов и открытые исследования</span></footer></body></html>')
