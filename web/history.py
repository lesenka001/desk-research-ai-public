"""Read-only public projections. Never call the mutating CRM snapshot loader."""

from datetime import timedelta, timezone

from bot.main import CURRENT_AUDIENCE_FINDING_SQL
from crm.public_history import Ledger

MOSCOW = timezone(timedelta(hours=3), 'MSK')
FIELDS = ('published_at', 'source', 'material_id', 'title', 'url', 'block_index',
          'block_position', 'block_title', 'value', 'audience', 'percent_base',
          'summary', 'evidence', 'topic', 'ir_applicability')


def day_of(stamp):
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(MOSCOW).date()


def crm_events(conn):
    ledger = Ledger()
    events = []
    # A server-side cursor bounds memory used by private report rows.
    with conn.cursor(name='public_crm_history', withhold=True) as cursor:
        cursor.execute("SELECT id, created_at, report FROM crm_history WHERE kind = 'import' ORDER BY id")
        for event_id, stamp, report in cursor:
            summary = ledger.read(report)
            if summary.pop('visible'):
                events.append(dict(date=day_of(stamp), stamp=stamp, order=event_id, **summary))
    return events


def findings(conn, material_ids):
    if not material_ids:
        return []
    rows = conn.execute(
        """SELECT m.published_at, s.name, m.id, m.title, m.url,
                  f.block_index, f.block_position, f.block_title, f.value,
                  f.audience, f.percent_base, f.summary, f.evidence, f.topic,
                  f.ir_applicability
           FROM findings f JOIN materials m ON m.id = f.material_id
           JOIN sources s ON s.id = m.source_id
           WHERE m.id = ANY(%s) AND """ + CURRENT_AUDIENCE_FINDING_SQL + """
           ORDER BY m.published_at DESC NULLS LAST, m.id DESC,
                    f.block_index, f.block_position, f.finding_index, f.id""",
        (list(material_ids),)).fetchall()
    groups = {}
    for row in rows:
        item = dict(zip(FIELDS, row))
        material_id = item['material_id']
        group = groups.setdefault(material_id, {key: item[key] for key in
                                 ('material_id', 'published_at', 'source', 'title', 'url')})
        group.setdefault('findings', []).append({key: item[key] for key in FIELDS[5:]})
    return list(groups.values())


def updates(conn, before=None):
    # One repeatable-read snapshot keeps selected days and their contents aligned.
    with conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        crm = crm_events(conn)
        materials = conn.execute(
            """SELECT m.id, (SELECT min(first_f.created_at) FROM findings first_f
                           WHERE first_f.material_id = m.id) AS first_seen
               FROM materials m WHERE EXISTS
               (SELECT 1 FROM findings f WHERE f.material_id = m.id AND """
            + CURRENT_AUDIENCE_FINDING_SQL + ')').fetchall()
        material_days = {mid: day_of(stamp) for mid, stamp in materials}
        all_days = {e['date'] for e in crm} | set(material_days.values())
        available = sorted((d for d in all_days if before is None or d < before), reverse=True)
        selected = available[:30]
        selected_set = set(selected)
        current = findings(conn, [mid for mid, day in material_days.items() if day in selected_set])
        buckets = {day: dict(date=day, crm=[], materials=[], count=0, topics=[]) for day in selected}
        for event in reversed(crm):
            if event['date'] in buckets:
                # Strict allowlist: filename, PN, raw rows, IR and descriptions stay private.
                buckets[event['date']]['crm'].append({key: event[key] for key in
                                                     ('start', 'end', 'projects', 'audiences')})
        for material in current:
            bucket = buckets[material_days[material['material_id']]]
            bucket['materials'].append(material)
            bucket['count'] += len(material['findings'])
            for finding in material['findings']:
                topic = (finding['topic'] or material['title']).strip()
                if topic and topic not in bucket['topics']:
                    bucket['topics'].append(topic)
        return dict(days=list(buckets.values()),
                    next_before=selected[-1].isoformat() if len(available) > 30 else None)


def research(conn, page=1):
    with conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        rows = conn.execute(
            """SELECT m.id FROM materials m WHERE EXISTS
               (SELECT 1 FROM findings f WHERE f.material_id = m.id AND """
            + CURRENT_AUDIENCE_FINDING_SQL + """ )
               ORDER BY m.published_at DESC NULLS LAST, m.id DESC LIMIT 21 OFFSET %s""",
            ((page - 1) * 20,)).fetchall()
        return dict(materials=findings(conn, [row[0] for row in rows[:20]]),
                    page=page, has_more=len(rows) > 20)
