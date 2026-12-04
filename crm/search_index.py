"""Versioned searchable projection; full CRM reads are restricted to background sync."""
import json

from psycopg.types.json import Jsonb

import db
from crm import search_data as data

FORMAT = 'crm-search-index-v1'
PUBLISH_LOCK = 8008
COLUMNS = ('id','aorg','text_key','profile_key','route_key','facts','profile','route',
           'domains','actions','terms','source_text','field_date')
DOCUMENT_SQL = """setweight(to_tsvector('russian',
    coalesce(profile->>'behavior','') || ' ' || coalesce(route->>'summary','') || ' ' ||
    array_to_string(terms,' ')), 'A') ||
    setweight(to_tsvector('russian',source_text), 'B') ||
    setweight(to_tsvector('russian',coalesce(profile->>'conditions','')), 'D')"""


def route_key(group, model, version):
    return data.digest([version, model, group['text_key']])


def status(conn, model, version):
    row = conn.execute('SELECT s.revision,d.revision,s.format,s.model,s.route_version,s.total,s.enriched '
                       'FROM crm_search_state s CROSS JOIN crm_dataset d WHERE s.id=1 AND d.id=1').fetchone()
    if row is None or row[0] != row[1] or row[2:5] != (FORMAT,model,version):
        raise data.NotReady('Поисковая проекция обновляется. Попробуйте немного позже.')
    return dict(revision=row[0],total=row[5],enriched=row[6])


def sync_projection(model, version):
    with data.connection() as conn:
        try:
            status(conn,model,version)
            return False
        except data.NotReady:
            row = conn.execute('SELECT data,revision FROM crm_dataset WHERE id=1').fetchone()
    if row is None:
        raise data.NotReady('CRM еще не готова.')
    groups = data.project_groups(row[0])
    return publish_projection(groups,row[1],model,version)


def publish_projection(groups, revision, model, version, before_publish=None):
    """COPY staging, then a short shared source lock guards the atomic switch."""
    known = data.profiles([data.profile_key(g,model) for g in groups])
    keys = [route_key(g,model,version) for g in groups]
    with data.connection() as conn:
        routes = dict(conn.execute('SELECT key,metadata FROM crm_search_routes WHERE key=ANY(%s)',(keys,)).fetchall()) if keys else {}
    with db.connect(timeout=5) as conn:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='120s'")
            conn.execute('SELECT pg_advisory_xact_lock(%s)',(PUBLISH_LOCK,))
            conn.execute('CREATE TEMP TABLE crm_search_stage (LIKE crm_search_groups INCLUDING DEFAULTS) ON COMMIT DROP')
            with conn.cursor().copy('COPY crm_search_stage ('+','.join(COLUMNS)+') FROM STDIN') as copy:
                for g in groups:
                    pk,rk = data.profile_key(g,model),route_key(g,model,version)
                    profile,route = known.get(pk,{}),routes.get(rk,{})
                    copy.write_row((g['id'],g['aorg'],g['text_key'],pk,rk,Jsonb(g),Jsonb(profile),Jsonb(route),
                                    route.get('domains',[]),route.get('actions',[]),route.get('terms',[]),
                                    '\n'.join(g['descriptions']),g['date']))
            conn.execute('UPDATE crm_search_stage SET document='+DOCUMENT_SQL)
            if before_publish:
                before_publish()
            current = conn.execute('SELECT revision FROM crm_dataset WHERE id=1 FOR SHARE').fetchone()
            if current is None or current[0] != revision:
                return False
            fields = COLUMNS+('document',)
            changes = ','.join(f'{c}=EXCLUDED.{c}' for c in fields if c!='id')
            conn.execute('INSERT INTO crm_search_groups ('+','.join(fields)+') SELECT '+','.join(fields)+
                         ' FROM crm_search_stage WHERE true ON CONFLICT(id) DO UPDATE SET '+changes+
                         ' WHERE crm_search_groups.facts IS DISTINCT FROM EXCLUDED.facts '
                         'OR crm_search_groups.profile IS DISTINCT FROM EXCLUDED.profile '
                         'OR crm_search_groups.route IS DISTINCT FROM EXCLUDED.route '
                         'OR crm_search_groups.route_key <> EXCLUDED.route_key '
                         'OR crm_search_groups.profile_key <> EXCLUDED.profile_key')
            conn.execute('DELETE FROM crm_search_groups g WHERE NOT EXISTS '
                         '(SELECT 1 FROM crm_search_stage s WHERE s.id=g.id)')
            enriched = sum(bool(routes.get(k)) for k in keys)
            conn.execute('UPDATE crm_search_state SET revision=%s,format=%s,model=%s,route_version=%s,'
                         'total=%s,enriched=%s,updated_at=now() WHERE id=1',
                         (revision,FORMAT,model,version,len(groups),enriched))
    return True


def pending(model, version, limit=32):
    with data.connection() as conn:
        status(conn,model,version)
        rows = conn.execute("SELECT route_key,facts->'descriptions',profile FROM crm_search_groups "
                            "WHERE route='{}'::jsonb ORDER BY id LIMIT %s",(limit,)).fetchall()
    return [dict(id=key,descriptions=descriptions,profile=profile) for key,descriptions,profile in rows]


def save_route(key, metadata):
    """Only the derivative tables change; route_key prevents attaching to changed text."""
    with data.connection() as conn:
        with conn.transaction():
            conn.execute('SELECT pg_advisory_xact_lock(%s)',(PUBLISH_LOCK,))
            conn.execute('INSERT INTO crm_search_routes(key,metadata) VALUES(%s,%s) '
                         'ON CONFLICT(key) DO UPDATE SET metadata=EXCLUDED.metadata,updated_at=now()',
                         (key,Jsonb(metadata)))
            conn.execute('UPDATE crm_search_groups SET route=%s,domains=%s,actions=%s,terms=%s WHERE route_key=%s',
                         (Jsonb(metadata),metadata['domains'],metadata['actions'],metadata['terms'],key))
            conn.execute('UPDATE crm_search_groups SET document='+DOCUMENT_SQL+' WHERE route_key=%s',(key,))
            conn.execute("UPDATE crm_search_state SET enriched=(SELECT count(*) FROM crm_search_groups "
                         "WHERE route<>'{}'::jsonb),updated_at=now() WHERE id=1")


def facts(ids, revision, model, version, deadline=None):
    with data.connection(deadline) as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            info = status(conn,model,version)
            if info['revision'] != revision:
                raise data.NotReady('База обновилась во время поиска. Повторите запрос.')
            rows = conn.execute('SELECT id,facts FROM crm_search_groups WHERE id=ANY(%s)',(ids,)).fetchall()
    return dict(rows),info
