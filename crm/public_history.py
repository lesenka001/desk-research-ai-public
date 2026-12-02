"""Small public CRM summaries; raw import reports never leave this module."""

from datetime import date

from crm.domain import audience_key


class Ledger:
    """Replay import-time evidence, never today's CRM snapshot."""

    def __init__(self):
        self.pns = set()
        self.audiences = set()
        self.complete = True

    def read(self, report):
        rows = report.get('rows')
        if not isinstance(rows, list):
            self.complete = False
            return dict(visible=True, start=None, end=None, projects=None, audiences=None)
        admitted, uncertain = {}, {}
        for entry in rows:
            data = entry.get('data') or {}
            pn = data.get('pn')
            if entry.get('reasons') or entry.get('pending') or entry.get('status') == 'excluded':
                continue
            flag = entry.get('public_admitted')
            if flag is False:
                continue
            # An old added row cannot inherit a previous keep/exclude decision.
            # Old unchanged/updated rows do not prove that an IQR exclusion is absent.
            if flag is True or (entry.get('status') == 'added' and pn not in self.pns):
                admitted[pn] = data
            elif entry.get('status') in ('added', 'updated', 'unchanged'):
                uncertain[pn] = data
            else:
                uncertain[pn] = data
        before_pns = set(self.pns)
        before_audiences = set(self.audiences)
        for pn, data in admitted.items():
            if not pn or not data.get('audience'):
                self.complete = False
                continue
            if pn not in self.pns:
                self.pns.add(pn)
                self.audiences.add(audience_key(data['audience']))
        # Missing evidence can affect every subsequent novelty comparison.
        if any(pn not in before_pns and pn not in admitted for pn in uncertain):
            self.complete = False
        dates = []
        date_unknown = any(pn not in admitted or data != admitted[pn]
                           for pn, data in uncertain.items())
        for data in admitted.values():
            try:
                dates.append(date.fromisoformat(data['date']))
            except (TypeError, ValueError, KeyError):
                date_unknown = True
        summary = dict(visible=bool(admitted or uncertain),
                       start=min(dates).isoformat() if dates and not date_unknown else None,
                       end=max(dates).isoformat() if dates and not date_unknown else None,
                       projects=len(self.pns - before_pns) if self.complete else None,
                       audiences=len(self.audiences - before_audiences) if self.complete else None)
        saved = report.get('public_summary')
        if isinstance(saved, dict) and saved.get('version') == 1:
            # Preserve the published snapshot even after later manual decisions.
            summary = {key: saved.get(key) for key in summary}
        return summary


def summaries(reports):
    ledger = Ledger()
    return [ledger.read(report) for report in reports]


def attach(report, state, previous_reports):
    """Called inside the existing import transaction and dataset row lock."""
    for entry in report['rows']:
        data = entry['data']
        record = state['projects'].get(data['pn'], {})
        accepted = record.get('accepted') or {}
        entry['public_admitted'] = bool(
            entry.get('status') != 'excluded' and not entry.get('reasons')
            and not entry.get('pending') and not record.get('pending')
            and not record.get('excluded') and not record.get('outlier')
            and accepted.get('data') == data)
    ledger = Ledger()
    for previous in previous_reports:
        ledger.read(previous)
    report['public_summary'] = dict(version=1, **ledger.read(report))
    return report
