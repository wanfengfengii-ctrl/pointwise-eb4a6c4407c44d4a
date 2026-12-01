from dataclasses import dataclass
import json


@dataclass(frozen=True)
class AirOperation:
    operation_id: str
    program_id: str
    feed: str
    source_no: int
    request_tick: int
    duration: int
    content: str
    status: str
    device_receipt_id: str | None
    start_tick: int | None
    end_tick: int | None

    @property
    def window(self):
        return self.request_tick, self.request_tick + self.duration

    @staticmethod
    def _row(row):
        if row is None:
            return None
        detail = json.loads(row['detail'])
        return AirOperation(
            row['operation_id'], row['program_id'], row['feed'], row['source_no'],
            row['request_tick'], detail['duration'], detail['content'], row['status'],
            detail.get('device_receipt_id'), detail.get('start_tick'), detail.get('end_tick'),
        )


class AirStore:
    """Desk-level registry for trial programs and their shared-speaker operations."""

    def __init__(self, database):
        self.database = database

    def initialize(self):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS trial_programs (program_id TEXT PRIMARY KEY)
            ''')
            connection.execute('''
                CREATE TABLE IF NOT EXISTS ordinary_programs (program_id TEXT PRIMARY KEY)
            ''')
            connection.execute('''
                CREATE TABLE IF NOT EXISTS air_operations (
                    operation_id TEXT PRIMARY KEY, program_id TEXT NOT NULL, feed TEXT NOT NULL,
                    source_no INTEGER NOT NULL, request_tick INTEGER NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('pending', 'played', 'missed')),
                    detail TEXT NOT NULL
                )
            ''')

    # --- program mode registry ------------------------------------------

    def is_trial(self, program_id, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.is_trial(program_id, reader)
        return connection.execute(
            'SELECT 1 FROM trial_programs WHERE program_id = ?', (program_id,)
        ).fetchone() is not None

    def is_ordinary(self, program_id, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.is_ordinary(program_id, reader)
        return connection.execute(
            'SELECT 1 FROM ordinary_programs WHERE program_id = ?', (program_id,)
        ).fetchone() is not None

    def register_trial(self, program_id, connection):
        connection.execute(
            'INSERT INTO trial_programs (program_id) VALUES (?) ON CONFLICT DO NOTHING',
            (program_id,),
        )

    def register_ordinary(self, program_id, connection):
        connection.execute(
            'INSERT INTO ordinary_programs (program_id) VALUES (?) ON CONFLICT DO NOTHING',
            (program_id,),
        )

    # --- operations -----------------------------------------------------

    def get_operation(self, operation_id):
        with self.database.transaction() as connection:
            row = connection.execute(
                'SELECT * FROM air_operations WHERE operation_id = ?', (operation_id,)
            ).fetchone()
            return AirOperation._row(row)

    def save_operation(self, operation, connection):
        detail = {'duration': operation.duration, 'content': operation.content}
        if operation.device_receipt_id is not None:
            detail['device_receipt_id'] = operation.device_receipt_id
        if operation.start_tick is not None:
            detail['start_tick'] = operation.start_tick
            detail['end_tick'] = operation.end_tick
        connection.execute('''
            INSERT INTO air_operations
                (operation_id, program_id, feed, source_no, request_tick, status, detail)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (operation_id) DO UPDATE SET status = excluded.status, detail = excluded.detail
        ''', (operation.operation_id, operation.program_id, operation.feed, operation.source_no,
              operation.request_tick, operation.status, json.dumps(detail, ensure_ascii=False)))

    def active_operations(self, connection):
        rows = connection.execute('''
            SELECT * FROM air_operations WHERE status IN ('pending', 'played') ORDER BY rowid
        ''')
        return [AirOperation._row(row) for row in rows]

    def latest_operation(self, program_id, feed, connection):
        row = connection.execute('''
            SELECT * FROM air_operations WHERE program_id = ? AND feed = ?
            ORDER BY rowid DESC LIMIT 1
        ''', (program_id, feed)).fetchone()
        return AirOperation._row(row)
