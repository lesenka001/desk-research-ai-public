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


def read_status(model, version, deadline=None):
    with data.connection(deadline) as conn:
        return status(conn,model,version)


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
    with db.connect(timeout=5) as conn:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='120s'")
            conn.execute('SELECT pg_advisory_xact_lock(%s)',(PUBLISH_LOCK,))
            conn.execute('CREATE TEMP TABLE crm_search_stage (LIKE crm_search_groups INCLUDING DEFAULTS) ON COMMIT DROP')
            with conn.cursor().copy('COPY crm_search_stage ('+','.join(COLUMNS)+') FROM STDIN') as copy:
                for g in groups:
                    pk,rk = data.profile_key(g,model),route_key(g,model,version)
                    copy.write_row((g['id'],g['aorg'],g['text_key'],pk,rk,Jsonb(g),Jsonb({}),Jsonb({}),
                                    [],[],[],
                                    '\n'.join(g['descriptions']),g['date']))
            # Read derivative caches under the same lock as save_route: a completed
            # enrichment must never be overwritten by an earlier Python snapshot.
            conn.execute('UPDATE crm_search_stage s SET profile=p.profile FROM crm_search_profiles p '
                         'WHERE s.profile_key=p.key')
            conn.execute("UPDATE crm_search_stage s SET route=r.metadata, "
                         "domains=ARRAY(SELECT jsonb_array_elements_text(r.metadata->'domains')), "
                         "actions=ARRAY(SELECT jsonb_array_elements_text(r.metadata->'actions')), "
                         "terms=ARRAY(SELECT jsonb_array_elements_text(r.metadata->'terms')) "
                         'FROM crm_search_routes r WHERE s.route_key=r.key')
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
                         'OR crm_search_groups.document IS DISTINCT FROM EXCLUDED.document '
                         'OR crm_search_groups.route_key <> EXCLUDED.route_key '
                         'OR crm_search_groups.profile_key <> EXCLUDED.profile_key')
            conn.execute('DELETE FROM crm_search_groups g WHERE NOT EXISTS '
                         '(SELECT 1 FROM crm_search_stage s WHERE s.id=g.id)')
            enriched = conn.execute("SELECT count(*) FROM crm_search_stage WHERE route<>'{}'::jsonb").fetchone()[0]
            conn.execute('UPDATE crm_search_state SET revision=%s,format=%s,model=%s,route_version=%s,'
                         'total=%s,enriched=%s,updated_at=now() WHERE id=1',
                         (revision,FORMAT,model,version,len(groups),enriched))
    return True


def pending(model, version, limit=32):
    with data.connection() as conn:
        status(conn,model,version)
        rows = conn.execute("SELECT route_key,descriptions,profile FROM (SELECT DISTINCT ON(route_key) "
                            "route_key,facts->'descriptions' descriptions,profile,attempted_at "
                            "FROM crm_search_groups WHERE route='{}'::jsonb "
                            'ORDER BY route_key,attempted_at,id) p ORDER BY attempted_at,route_key LIMIT %s',
                            (limit,)).fetchall()
    return [dict(id=key,descriptions=descriptions,profile=profile) for key,descriptions,profile in rows]


def mark_attempt(keys):
    with data.connection() as conn:
        conn.execute('UPDATE crm_search_groups SET attempted_at=now() WHERE route_key=ANY(%s)',(keys,))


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


def text_query(conn, values):
    if not values:return None
    # Model supplies plain phrases only; PostgreSQL constructs and quotes tsquery.
    return conn.execute("SELECT to_tsquery('russian',string_agg('('||q::text||')',' | ')) "
                        "FROM (SELECT plainto_tsquery('russian',v) q FROM unnest(%s::text[]) v) p "
                        'WHERE numnode(q)>0',(values,)).fetchone()[0]


def candidate_pool(conn, query, domains, actions, routed=False):
    predicates,params=[],[]
    if query:
        predicates.append('document @@ %s::tsquery');params.append(query)
    if routed or not query:
        if domains:
            predicates.append('domains && %s::text[]');params.append(domains)
        if actions:
            predicates.append('actions && %s::text[]');params.append(actions)
        if not domains and not actions:
            return []
    if not predicates:return []
    # Frequency ranking avoids combinatorial cover-density work for broad OR expansions.
    score='ts_rank(document,%s::tsquery,32)' if query else '0::real'
    score_params=[query] if query else []
    sql=('WITH scored AS (SELECT id,aorg,field_date,'+score+' AS score FROM crm_search_groups WHERE '
         +' AND '.join(predicates)+'), diverse AS (SELECT *,row_number() OVER '
         '(PARTITION BY aorg ORDER BY score DESC,field_date DESC,id) AS member FROM scored) '
         'SELECT id,aorg,score FROM diverse WHERE member<=2 ORDER BY score DESC,field_date DESC,id LIMIT 120')
    return conn.execute(sql,score_params+params).fetchall()


def merge_pools(pools):
    chosen=[]
    for pool,reserve in zip(pools,(40,10,10)):
        added=0
        for _,aorg,_ in pool:
            if aorg not in chosen:
                chosen.append(aorg);added+=1
                if added>=reserve:break
    for pool in pools:
        for _,aorg,_ in pool:
            if len(chosen)>=60:break
            if aorg not in chosen:chosen.append(aorg)
    # Preserve at most two groups of each selected project across independent pools.
    by_project={aorg:{} for aorg in chosen}
    for pool in pools:
        for key,aorg,score in pool:
            if aorg in by_project:
                by_project[aorg][key]=max(score,by_project[aorg].get(key,float('-inf')))
    return [key for aorg in chosen for key,_ in sorted(by_project[aorg].items(),key=lambda p:(-p[1],p[0]))[:2]]


def candidates(route, query, model, version, deadline=None):
    with data.connection(deadline) as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            info=status(conn,model,version)
            primary=text_query(conn,route['primary_terms'] or route['terms'] or [query])
            expanded=text_query(conn,list(dict.fromkeys(route['terms']+route['primary_terms'])))
            domains=[v for v in route['domains'] if v!='other']
            actions=[v for v in route['actions'] if v!='other']
            pools=[candidate_pool(conn,primary,[],[]),
                   candidate_pool(conn,expanded,domains,actions,True),
                   candidate_pool(conn,expanded,[],[]) if expanded else candidate_pool(conn,None,domains,actions)]
            ids=merge_pools(pools)
            if not ids:return info,[]
            rows=conn.execute('SELECT id,facts,profile,route FROM crm_search_groups WHERE id=ANY(%s)',(ids,)).fetchall()
            found={key:dict(facts,profile=profile,routing=metadata) for key,facts,profile,metadata in rows}
    return info,[found[key] for key in ids]
