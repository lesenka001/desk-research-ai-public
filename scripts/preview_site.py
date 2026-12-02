"""Build reviewable SPEC006 HTML using synthetic data, without opening a database."""

from datetime import date
from pathlib import Path
import posixpath
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from web import pages
from web.crm import login_page


def sample():
    def material(title,source,topic,findings):
        return dict(material_id=1,title=title,source=source,url='https://example.org/research',
                    published_at=date(2026,12,1),findings=[dict(block_index=1,block_title=topic,
                    value=value,summary=text,audience='Жители России 18+',percent_base='Все опрошенные',
                    evidence=text,topic=topic) for value,text in findings])
    shopping=material('Как меняются привычки покупателей','Пример источника','Покупки',[
        ('38%','38% опрошенных покупали подержанные товары за последний год.'),
        ('24%','24% опрошенных сравнивают цены перед каждой покупкой.')])
    finance=material('Повседневные финансовые решения','Пример источника','Финансы',[
        ('47%','47% опрошенных используют мобильное приложение банка ежедневно.')])
    return dict(days=[dict(date=date(2026,12,2),
                    crm=[dict(start='2026-09-01',end='2026-10-31',projects=100,audiences=70)],
                    materials=[shopping,finance],count=3,topics=['Покупки','Финансы']),
                    dict(date=date(2026,11,28),crm=[dict(start='2026-07-01',end='2026-08-31',projects=86,audiences=52)],
                         materials=[],count=0,topics=[]),
                    dict(date=date(2026,11,25),crm=[],materials=[finance],count=1,topics=['Финансы'])],next_before=None)


def build():
    target=ROOT/'_temp/local-preview/spec006'
    data=sample()
    documents={'index.html':pages.home(data),
               'research/index.html':pages.archive(dict(materials=data['days'][0]['materials'],page=1,has_more=False)),
               'calculate-ir/index.html':pages.future('/calculate-ir'),
               'crm-search/index.html':pages.future('/crm-search'),
               'crm/index.html':login_page(),
               'empty.html':pages.home(dict(days=[],next_before=None)),
               'error.html':pages.error_page(503)}
    routes={'/':'index.html','/research':'research/index.html','/calculate-ir':'calculate-ir/index.html',
            '/crm-search':'crm-search/index.html','/crm':'crm/index.html'}
    for name,content in documents.items():
        parent=posixpath.dirname(name) or '.'
        for route,file in routes.items():
            content=content.replace(f'href="{route}"',f'href="{posixpath.relpath(file,parent)}"')
        content=content.replace('src="/site.js"',f'src="{posixpath.relpath("site.js",parent)}"')
        content=content.replace('<body class="public-site">','<body class="public-site"><div class="preview-banner">HTML-превью · все показатели и тексты исследований демонстрационные</div>')
        content=content.replace('<body>','<body><div class="preview-banner">HTML-превью · форма входа не подключена</div>')
        if name=='crm/index.html':
            content=content.replace('action="/crm/login" method="post"','onsubmit="return false"')
        output=target/name
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(content,encoding='utf-8')
    (target/'site.js').write_text((ROOT/'web/site.js').read_text(encoding='utf-8'),encoding='utf-8')
    print(target/'index.html')
    return target


if __name__=='__main__': build()
