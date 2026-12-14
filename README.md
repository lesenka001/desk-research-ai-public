# Навигатор достижимости ЦА

Сервис собирает открытые исследования, публикует проверяемые процентные
характеристики аудиторий в web, Telegram и Mini App и хранит историю проектов CRM
на закрытой странице владельца `/crm`. Требования и
границы продукта закреплены в [PRD.md](PRD.md), правила отбора — в
[METHODOLOGY.md](METHODOLOGY.md).

## Память проекта

| Файл | Каноническая роль |
|---|---|
| [AGENTS.md](AGENTS.md) | Краткий брифинг, обязательный процесс SDD и правила работы |
| [PRD.md](PRD.md) | Требования продукта, пользователь, ценность, KPI и границы |
| [KANBAN.md](KANBAN.md) | Активная работа, бэклог и будущие идеи |
| [PROGRESS.md](PROGRESS.md) | Вехи, решения с причинами и точка входа новой сессии |
| [METHODOLOGY.md](METHODOLOGY.md) | Источники, определения и правила отбора находок |
| `README.md` | Инвентарь, архитектура, запуск и воспроизведение |

## Инвентарь

| Путь | Роль |
|---|---|
| `main.py` | Общая точка входа для четырёх сервисных блоков |
| `collector/` | Обнаружение публикаций, загрузка и очистка текста |
| `worker/` | Запрос к модели, валидация и сохранение находок |
| `worker/policy.py` | Классификация таргетируемой базы и ограничение основных |
| `worker/targeting_criteria.json` | Канонический список таргетируемых критериев |
| `bot/` | Telegram-сводка и web-страница Mini App |
| `web/` | История пополнений, архив исследований, навигация и CRM |
| `crm/` | Приватный импорт CRM, расчеты волн и PostgreSQL-хранилище |
| `crm/search.py`, `crm/search_data.py`, `crm/search_index.py`, `crm/search_routing.py` | Поиск ЦА, факты групп, SQL-проекция и смысловые маршруты |
| `web/search.py` | Форма поиска и карточки проектов с копированием номеров |
| `crm/public_history.py` | Допуск строк и публичные сводки загрузок по полной истории |
| `web/history.py` | Read-only выборки дневной истории и архива |
| `web/layout.py`, `web/pages.py`, `web/site.css`, `web/site.js` | Общая навигация, шаблоны, оформление и добавление дней |
| `web/crm.py`, `web/crm.css` | Страница владельца `/crm`: загрузка, проверка, проекты и история |
| `db/` | Подключение к PostgreSQL, схема и SQL-запросы |
| `tests/` | Автоматические тесты источников, worker и интерфейсов |
| `quality_check.py` | Платная локальная проверка модели без записи в PostgreSQL |
| `scripts/release.py` | Приватный снимок развёрнутого релиза и откат одной командой |
| `scripts/preview_search.py` | Живое синтетическое превью поиска без CRM/модели |
| `scripts/benchmark_crm_search.py` | Нагрузочная проверка на выделенной локальной БД; `--live` вызывает модель |
| `tests/test_search_actions.cjs` | Node-тесты очистки поля и копирования в контролируемом JS-окружении |
| `scripts/preview_site.py` | Сборка HTML-превью на синтетических данных без БД |
| `specs/` | Новые спецификации в формате `spec.md`, `plan.md`, `tasks.md` |
| `_temp/spec-history/` | Сохранённые завершённые SPEC старого формата |
| `_temp/legacy-sample-data/` | Оригиналы прототипа из Git в `tracked-originals/`; рабочие копии локальные, runtime не использует |
| `_temp/maintenance-history/` | Исходные снимки документов, инвентари и отчеты проверок уборки |
| `_temp/local-preview/` | Локальные HTML-превью SPEC 005/006; не входят в Git и Docker |
| `_temp/local-crm-draft/` | Отложенный черновик локального запуска; не используется и не публикуется |
| `_temp/` | Локальные отчёты, превью, интервью и другие завершённые артефакты |
| `.agents/` и `skills-lock.json` | Локальный навык `human-in-the-loop` и фиксация его источника |
| `.env.example` | Шаблон переменных без секретов |
| `.env` | Приватные локальные настройки; не добавляются в Git |
| `.gitignore`, `.dockerignore` | Исключения Git и Docker-контекста |
| `.gitattributes` | Сохранение исходных байтов исторического CSV при переносе |
| `Dockerfile`, `docker-compose.yml` | Сборка и развёртывание в Coolify |
| `requirements.txt`, `.python-version` | Python-зависимости и версия среды |

В Git из `_temp/` сохраняются только исторические SPEC и исходные файлы
прототипа с их README. Остальные отчеты, превью и резервные копии локальные.

`.git/` содержит метаданные репозитория, `.venv/` — локальное окружение Python;
их не переносят при уборке. Роли завершённых экспериментов и правильный ключ
последней слепой оценки описаны в `_temp/blind-model-eval/README.md`.

## Архитектура

```text
ФОМ / НАФИ / Data Insight / Банк России
                 │
             collector
                 │
             PostgreSQL
                 │
       worker + internal Open WebUI model
                 │
        web + Telegram + Mini App

Excel CRM → закрытая страница web /crm → PostgreSQL
                         │
                 проверка ЦА и выбросов,
                 группы волн и показатели IR
```

Все блоки вызываются через `python main.py <block>`. При старте каждый сервис
инициализирует общую схему PostgreSQL под advisory lock. Collector выполняет
один проход и завершается; worker, web и bot работают постоянно.

## Локальное воспроизведение

Нужны Python 3.12+ и PostgreSQL.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Минимальные значения в `.env`:

```text
DATABASE_URL=postgresql://user:password@localhost:5432/desk_research
OPENWEBUI_BASE_URL=https://inside.omirussia.ru
OPENWEBUI_API_KEY=...
MODEL=qwen3.8-27b
MAX_OUTPUT_TOKENS=10000
MAX_FINDINGS_PER_MATERIAL=30
PROMPT_VERSION=audience-primary-findings-v7
```

В действующей среде, включая Coolify, задайте `PROMPT_VERSION` равной
`audience-primary-findings-v7` либо удалите переменную, чтобы применилось
значение по умолчанию из Compose. Явные значения старых версий v5/v6
перекрывают значение по умолчанию; worker отклоняет их до обращения к API и БД,
чтобы новые результаты не записывались под версией прежней интерпретации.

Ключ задаётся только в локальной среде или секретах Coolify. После настройки
ключа узнайте доступные ID моделей через Open WebUI:

```powershell
(Invoke-RestMethod -Uri "$env:OPENWEBUI_BASE_URL/api/models" -Headers @{ Authorization = "Bearer $env:OPENWEBUI_API_KEY" }).data | Select-Object id, name
```

Рабочая модель — `qwen3.8-27b`. Worker отключает её рассуждения параметром
`chat_template_kwargs.enable_thinking=false` и ожидает ответ API до 240 секунд.
Правила извлечения и публикации находятся в [METHODOLOGY.md](METHODOLOGY.md).
Перед запуском проверьте
доступность внутреннего адреса из среды worker и выполните контрольный прогон
`quality_check.py` без записи в PostgreSQL. Если модель не принимает строгую
JSON-схему, worker пробует режим JSON-объекта и проверяет ответ локально.
Контрольный отчёт показывает `reasoning_tokens` и сообщает, если у Qwen
рассуждения не отключились или API не вернул этот счётчик.

Поля разметки, совместимость старых записей и настройки SPEC 003 описаны в
[runtime.md](specs/003-primary-findings-comparison/runtime.md).

Импорт переменных в PowerShell:

```powershell
Get-Content .env | ForEach-Object {
    if ($_ -and -not $_.StartsWith('#')) {
        $name, $value = $_ -split '=', 2
        [Environment]::SetEnvironmentVariable($name, $value, 'Process')
    }
}
```

Для небольшого первого запуска:

```powershell
$env:MAX_PER_SOURCE = '3'
$env:WORKER_BATCH_SIZE = '10'
python main.py collector
python main.py worker
```

В отдельных окнах:

```powershell
python main.py web
python main.py bot
```

Web доступен на `http://localhost:8000`, Mini App бота — на
`http://localhost:8080`. Без `TELEGRAM_TOKEN` web-часть bot всё равно работает;
для Telegram Mini App нужен публичный HTTPS-адрес в `MINI_APP_URL`.

Страница владельца `/crm` доступна после настройки `CRM_OWNER_PASSWORD`
(от 12 символов). `CRM_COOKIE_SECURE=true` обязателен для HTTPS; `false`
используется только при локальной HTTP-разработке. Принятые CRM-данные и история
хранятся в PostgreSQL постоянно, Excel-файл не сохраняется. Запуск, приемка и
ограничения импорта: [SPEC 004 runtime](specs/004-crm-project-import/runtime.md).
Тип проекта, группы ЦА и исправления проверки описаны в
[SPEC 005](specs/005-crm-project-type-audience-selection/spec.md); совместимость
данных, приемка и границы проверки — в ее [runtime.md](specs/005-crm-project-type-audience-selection/runtime.md).
При отказе собственной формы сообщением «Запрос с другого сайта отклонен»
учитывайте исправление [T6](specs/004-crm-project-import/hotfix-login.md).

## Проверка

Поиск похожих проектов `/crm-search` реализован по
[SPEC 007](specs/007-crm-semantic-search/spec.md) и
[SPEC 008](specs/008-crm-search-routing/spec.md). Маршрутизация, масштаб,
обновление индекса и открытая приемка: [runtime SPEC008](specs/008-crm-search-routing/runtime.md).
Нормализация запроса и разрешение повторов групп — [SPEC009](specs/009-crm-search-result-resilience/spec.md),
очистка ЦА и копирование аорг/PN — [SPEC010](specs/010-crm-search-clear-copy/spec.md).
Текущий этап публикации и приемки находится в [PROGRESS.md](PROGRESS.md).
`crm/search_data.py` — общие ключи/профили, `crm/search_index.py` — полная SQL-проекция
и индексированный отбор, `crm/search_routing.py` — смысловые метки и понятия,
`crm/search.py` — фон и ограниченные модельные сравнения, `web/search.py` — форма
и карточки. Для синтетического превью без CRM запустите
`.\.venv\Scripts\python.exe -B scripts/preview_search.py` и откройте
http://127.0.0.1:8768/crm-search. Ответ формы в этом режиме фиксирован,
настоящий поиск использует внутренний Open WebUI и принятую PostgreSQL-базу.
Нагрузочная проверка без production:
`.\.venv\Scripts\python.exe -B scripts/benchmark_crm_search.py --live`
с защищенным IR_TEST_DATABASE_URL из runtime SPEC008.

Полный набор тестов:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

Проверка действий формы и копирования (нужен Node.js):

```powershell
node --test tests/test_search_actions.cjs
node --check web/site.js
```

Проверка модели на свежих публикациях без изменения базы:

```powershell
$env:QUALITY_TOTAL_ITEMS = '1'
$env:QUALITY_REPORT_PATH = '_temp/quality-reports/quality_report.json'
python quality_check.py
```

Задавайте `QUALITY_REPORT_PATH`: текущий код по умолчанию пишет отчёт в корень.
Изменение этого значения по умолчанию находится в `KANBAN.md` и требует SPEC.

## Повторная обработка

Обычный безопасный режим:

```text
PROMPT_VERSION=audience-primary-findings-v7
MAX_FINDINGS_PER_MATERIAL=30
REPROCESS_OLD=0
REPROCESS_MATERIAL_IDS=
```

Для контрольного прогона временно задайте `REPROCESS_OLD=1` и перечислите
конкретные ID в `REPROCESS_MATERIAL_IDS`. Не оставляйте список пустым: это
разрешит обработку всего архива. Правила и причины описаны в
[METHODOLOGY.md](METHODOLOGY.md).

Пример контрольной выборки: материал о подержанных товарах и два отрицательных
контроля с рыночными показателями:

```text
REPROCESS_OLD=1
REPROCESS_MATERIAL_IDS=<ID>,29,30
```

`<ID>` заменяется фактическим ID материала о подержанных товарах. После
проверки верните обычный безопасный режим, приведённый выше.

Полный архив запускается только после отдельного подтверждения пользователя.
Для такого запуска `REPROCESS_OLD=1`, а `REPROCESS_MATERIAL_IDS` оставляют
пустым только намеренно.

## Coolify

Приложение собирается из `docker-compose.yml`. Секреты задаются только через
Environment Variables Coolify. Ежедневный сбор запускается scheduled task:

```text
python main.py collector
```

После контрольного redeploy убедитесь, что worker завершил обработку, а web,
Telegram и Mini App показывают текущую версию находок. `.env`, токены, дампы и
внутренние рабочие файлы в Git не добавляются.

До внедрения снимите фактически работающий прежний релиз на хосте Docker и
проверьте возврат одной командой по
[инструкции отката](specs/003-primary-findings-comparison/rollback.md).
Локальная копия исходников не заменяет снимок развёрнутых образов и указателей
БД. Публикация коммитов в GitHub сама по себе не подтверждает deploy; фактический
этап и следующая точка входа записаны в [PROGRESS.md](PROGRESS.md).

Рабочий способ тестирования CRM — существующее приложение в Coolify. Разработка
переносного запуска на ноутбуке отложена; ее черновик в `_temp/local-crm-draft/`
не запускается и не входит в сборку. Не используйте его вместо инструкций выше.

## Веб-страницы и HTML-превью

Маршруты приложения: `/` — история загрузок CRM и основных находок,
`/research` — архив исследований с цитатами, `/calculate-ir` — заглушка будущего
расчета IR, `/crm-search` — поиск похожих ЦА, `/crm` — закрытая база владельца.
Требования и результаты: [SPEC 006](specs/006-home-update-history/spec.md)
и [runtime.md](specs/006-home-update-history/runtime.md). Фактический этап выпуска
и ограничения приемки — в PROGRESS.md.

Собрать HTML без БД: `.\.venv\Scripts\python.exe -B scripts/preview_site.py`.
Открыть `_temp/local-preview/spec006/index.html`. Все данные демонстрационные;
из этого файла доступны страницы меню. Превью не включается в Git/Docker.
Для Windows при работе с SQL-схемой задайте `PYTHONUTF8=1`, как в Docker.
Opt-in приемка PostgreSQL описана в runtime.md; production-БД не используется.
