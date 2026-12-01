from dataclasses import dataclass
import json

from edit.decision import CutOutcome
from schedule.lineup import FEEDS


class OrderIdentityConflict(RuntimeError):
    pass


@dataclass(frozen=True)
class CutOrder:
    request_id: str
    program_id: str
    source_no: int
    outcome: CutOutcome
    facts: dict[str, str]
    delivered: bool

    def to_dict(self):
        return {'request_id': self.request_id, 'program_id': self.program_id,
                'source_no': self.source_no, 'feeds': list(FEEDS), 'status': self.outcome.value}


class OrderStore:
    def __init__(self, database):
        self.database = database

    def initialize(self):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS cut_orders (
                    request_id TEXT PRIMARY KEY, program_id TEXT NOT NULL, source_no INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending', facts TEXT NOT NULL DEFAULT '{}',
                    delivered INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (program_id, source_no) REFERENCES sources (program_id, source_no)
                )
            ''')

    @staticmethod
    def _order(row):
        if row is None:
            return None
        return CutOrder(row['request_id'], row['program_id'], row['source_no'],
                        CutOutcome(row['status']), json.loads(row['facts']), bool(row['delivered']))

    def find_order(self, request_id, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.find_order(request_id, reader)
        row = connection.execute('SELECT * FROM cut_orders WHERE request_id = ?',
                                 (request_id,)).fetchone()
        return self._order(row)

    def bind_order(self, request_id, program_id, source_no):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                INSERT INTO cut_orders (request_id, program_id, source_no) VALUES (?, ?, ?)
                ON CONFLICT DO NOTHING
            ''', (request_id, program_id, source_no))
            order = self.find_order(request_id, connection)
            if (order.program_id, order.source_no) != (program_id, source_no):
                raise OrderIdentityConflict(f'request already bound: {request_id}')
            return order

    def save_progress(self, request_id, facts):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                UPDATE cut_orders SET facts = ? WHERE request_id = ? AND status = 'pending'
            ''', (json.dumps(facts, sort_keys=True), request_id))
            return self.find_order(request_id, connection)

    def save_outcome(self, request_id, outcome):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                UPDATE cut_orders SET status = ? WHERE request_id = ? AND status = 'pending'
            ''', (outcome.value, request_id))
            return self.find_order(request_id, connection)

    def mark_delivered(self, request_id):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                UPDATE cut_orders SET delivered = 1 WHERE request_id = ? AND status <> 'pending'
            ''', (request_id,))

    def undelivered(self):
        with self.database.transaction() as connection:
            rows = connection.execute('''
                SELECT * FROM cut_orders WHERE status <> 'pending' AND delivered = 0 ORDER BY rowid
            ''')
            return [self._order(row) for row in rows]

    def exists_for_program(self, program_id, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.exists_for_program(program_id, reader)
        return connection.execute(
            'SELECT 1 FROM cut_orders WHERE program_id = ? LIMIT 1', (program_id,)
        ).fetchone() is not None

    def list_final_by_program(self, program_id):
        with self.database.transaction() as connection:
            rows = connection.execute('''
                SELECT * FROM cut_orders WHERE program_id = ? AND status <> 'pending' ORDER BY rowid
            ''', (program_id,))
            return [self._order(row) for row in rows]
