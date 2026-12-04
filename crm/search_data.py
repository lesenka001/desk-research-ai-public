"""Read-only accepted CRM projection and disposable semantic profiles."""

import hashlib
import json

from psycopg.types.json import Jsonb

import db
from crm import domain

VERSION = 'crm-behavior-v1'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def project_groups(state):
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


def read_groups():
    # Never call store.load/upgrade/initialize from the employee search.
    with db.connect() as conn:
        row = conn.execute('SELECT data FROM crm_dataset WHERE id = 1').fetchone()
    if row is None:
        raise RuntimeError('CRM unavailable')
    return project_groups(row[0])


def profiles(keys):
    if not keys:
        return {}
    with db.connect() as conn:
        rows = conn.execute('SELECT key, profile FROM crm_search_profiles WHERE key = ANY(%s)',
                            (list(set(keys)),)).fetchall()
    return dict(rows)


def save_profile(key, profile):
    with db.connect() as conn:
        conn.execute('INSERT INTO crm_search_profiles(key, profile) VALUES (%s, %s) '
                     'ON CONFLICT (key) DO UPDATE SET profile = EXCLUDED.profile, updated_at = now()',
                     (key, Jsonb(profile)))
