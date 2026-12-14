"""Authoritative transactional persistence. The in-memory store is only a test double."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from threading import RLock
from uuid import uuid4

class Conflict(Exception): pass
class NotFound(Exception): pass

class MemoryStore:
    def __init__(self):
        self.cases, self.decisions, self.tickets = {}, {}, {}
        self.lock = RLock()
    @contextmanager
    def serialize(self, case_id):
        with self.lock: yield
    def save(self, case_id, report):
        with self.lock: return deepcopy(self.cases.setdefault(case_id,deepcopy(report)))
    def get(self, case_id):
        with self.lock:
            if case_id not in self.cases: raise NotFound(case_id)
            return snapshot(case_id, deepcopy(self.cases[case_id]),deepcopy(self.decisions.get(case_id)),deepcopy(self.tickets.get(case_id)))
    def decide(self, case_id, decision):
        validate_decision(decision)
        with self.lock:
            current=self.get(case_id)
            if not current['report']['draft']: raise Conflict('No actionable draft')
            if current['decision'] is not None:
                if current['decision'] != decision: raise Conflict('Decision is immutable')
                return current
            self.decisions[case_id]=deepcopy(decision)
            if decision['approved']:
                self.tickets[case_id]={'ticket_id':str(uuid4()),'draft':deepcopy(current['report']['draft'])}
            return self.get(case_id)


def validate_decision(d):
    if type(d.get('approved')) is not bool or any(not isinstance(d.get(k),str) or not d[k].strip() for k in ('reviewer','reason')):
        raise ValueError('Explicit boolean decision, reviewer and reason are required')


def snapshot(case_id, report, decision, ticket):
    status = 'NO_ACTION' if report['draft'] is None else 'AWAITING_APPROVAL'
    if decision: status = 'TICKET_CREATED' if ticket else 'DENIED'
    return {'case_id':str(case_id),'status':status,'report':report,'decision':decision,'ticket':ticket}

class PostgresStore:
    def __init__(self, dsn): self.dsn=dsn
    def connect(self):
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(self.dsn,row_factory=dict_row)
    def setup(self):
        with self.connect() as conn:
            conn.execute(Path(__file__).with_name('schema.sql').read_text())
    @contextmanager
    def serialize(self, case_id):
        # Session lock covers graph resume and checkpoint writes across processes.
        with self.connect() as conn:
            conn.execute('SELECT pg_advisory_lock(hashtextextended(%s, 0))',(str(case_id),))
            try: yield
            finally: conn.execute('SELECT pg_advisory_unlock(hashtextextended(%s, 0))',(str(case_id),))
    def save(self, case_id, report):
        from psycopg.types.json import Jsonb
        with self.connect() as conn:
            conn.execute('INSERT INTO exception_cases(case_id,report) VALUES (%s,%s) ON CONFLICT DO NOTHING',(case_id,Jsonb(report)))
            return conn.execute('SELECT report FROM exception_cases WHERE case_id=%s',(case_id,)).fetchone()['report']
    def _get(self, conn, case_id):
        row=conn.execute('''SELECT c.report,d.approved,d.reviewer,d.reason,t.ticket_id,t.draft
          FROM exception_cases c LEFT JOIN review_decisions d USING(case_id)
          LEFT JOIN support_tickets t USING(case_id) WHERE c.case_id=%s''',(case_id,)).fetchone()
        if row is None: raise NotFound(case_id)
        decision=None if row['approved'] is None else {k:row[k] for k in ('approved','reviewer','reason')}
        ticket=None if row['ticket_id'] is None else {'ticket_id':str(row['ticket_id']),'draft':row['draft']}
        return snapshot(case_id,row['report'],decision,ticket)
    def get(self, case_id):
        with self.connect() as conn: return self._get(conn,case_id)
    def decide(self, case_id, decision):
        from psycopg.types.json import Jsonb
        validate_decision(decision)
        with self.connect() as conn:
            conn.execute('SELECT case_id FROM exception_cases WHERE case_id=%s FOR UPDATE',(case_id,))
            current=self._get(conn,case_id)
            if current['report']['draft'] is None: raise Conflict('No actionable draft')
            if current['decision'] is not None:
                if current['decision'] != decision: raise Conflict('Decision is immutable')
                return current
            conn.execute('INSERT INTO review_decisions(case_id,approved,reviewer,reason) VALUES (%s,%s,%s,%s)',(case_id,decision['approved'],decision['reviewer'],decision['reason']))
            if decision['approved']:
                conn.execute('INSERT INTO support_tickets(ticket_id,case_id,draft) VALUES (%s,%s,%s)',(uuid4(),case_id,Jsonb(current['report']['draft'])))
            return self._get(conn,case_id)
