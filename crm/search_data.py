"""Read-only accepted CRM projection and disposable semantic profiles."""

import hashlib
import json
import math
import time
from contextlib import contextmanager

from psycopg.types.json import Jsonb
from psycopg import errors

import db
from crm import domain

VERSION = 'crm-behavior-v1'


class NotReady(RuntimeError):
    pass


class DeadlineExceeded(TimeoutError):
    pass


class DeadlineConnection:
    def __init__(self, conn, deadline):
        self.conn,self.deadline=conn,deadline

    def __getattr__(self,name):
        return getattr(self.conn,name)

    def execute(self,query,params=None):
        left=self.deadline-time.monotonic()
        if left<=0:raise DeadlineExceeded('search deadline')
        # SET does not acquire a data snapshot before SET TRANSACTION READ ONLY.
        self.conn.execute('SET statement_timeout TO '+str(max(1,int(min(5,left)*1000))))
        if time.monotonic()>=self.deadline:raise DeadlineExceeded('search deadline')
        try:
            return self.conn.execute(query,params)
        except errors.QueryCanceled:
            if time.monotonic()>=self.deadline-.01:
                raise DeadlineExceeded('search deadline') from None
            raise


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def project_groups(state):
    if state.get('projects') == {}:
        return []
    if state.get('metadata_version') != 5 or state.get('audience_matching_version') != 2:
        raise NotReady('База CRM требует обновления метаданных. Владельцу нужно один раз открыть раздел «База проектов».')
    result = []
    for summary in domain.summaries(state):
        rows = sorted(summary['rows'], key=lambda r: (r['date'], domain.pn_number(r['pn'])), reverse=True)
        descriptions = sorted(set(r['audience'].strip() for r in rows))
        meta = state.get('group_meta', {}).get(summary['aorg'], {}).get(summary['group'], {})
        result.append(dict(id=digest([summary['aorg'], summary['group']]),
                           text_key=digest(descriptions), descriptions=descriptions,
                           aorg=summary['aorg'], project_type=summary['project_type'],
                           known_count=summary['total'], label=meta.get('name', ''),
                           latest=summary['latest'], date=summary['date'], n=rows[0]['n'],
                           mean=summary['mean'], low=summary['low'], high=summary['high'],
                           count=summary['count'], rows=rows))
    return result


def semantic_revision(groups):
    return digest(sorted((g['id'], g['text_key']) for g in groups))


def profile_key(group, model):
    return digest([VERSION, model, group['text_key']])


@contextmanager
def connection(deadline=None):
    left = deadline-time.monotonic() if deadline else 5
    if left <= 0:
        raise DeadlineExceeded('search deadline')
    with db.connect(timeout=max(1, math.ceil(min(5, left)))) as conn:
        left = deadline-time.monotonic() if deadline else 5
        if left <= 0:
            raise DeadlineExceeded('search deadline')
        conn.execute("SELECT set_config('statement_timeout', %s, false)",
                     (str(max(1,int(min(5,left)*1000))),))
        yield DeadlineConnection(conn,deadline) if deadline else conn


def read_groups(deadline=None):
    # Never call store.load/upgrade/initialize from the employee search.
    with connection(deadline) as conn:
        row = conn.execute('SELECT data FROM crm_dataset WHERE id = 1').fetchone()
    if row is None:
        raise RuntimeError('CRM unavailable')
    return project_groups(row[0])


def profiles(keys, deadline=None):
    if not keys:
        return {}
    with connection(deadline) as conn:
        rows = conn.execute('SELECT key, profile FROM crm_search_profiles WHERE key = ANY(%s)',
                            (list(set(keys)),)).fetchall()
    return dict(rows)


def save_profile(key, profile):
    with connection() as conn:
        conn.execute('INSERT INTO crm_search_profiles(key, profile) VALUES (%s, %s) '
                     'ON CONFLICT (key) DO UPDATE SET profile = EXCLUDED.profile, updated_at = now()',
                     (key, Jsonb(profile)))
