from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ActualReceipt:
    feed: str
    program_id: str
    source_no: int
    sequence: int
    start_tick: int
    end_tick: int
    kind: str
    content: str
    operation_id: str | None = None
    device_receipt_id: str | None = None

    @property
    def duration(self):
        return self.end_tick - self.start_tick

    def to_dict(self):
        body = dict(asdict(self), duration=self.duration)
        if self.operation_id is None:
            body.pop('operation_id')
            body.pop('device_receipt_id')
        return body


class ReceiptStore:
    def __init__(self, feed, database):
        self.feed = feed
        self.database = database

    def initialize(self):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS actuals (
                    sequence INTEGER PRIMARY KEY, program_id TEXT NOT NULL, source_no INTEGER NOT NULL,
                    start_tick INTEGER NOT NULL, end_tick INTEGER NOT NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('original', 'silence')), content TEXT NOT NULL,
                    UNIQUE (program_id, source_no),
                    FOREIGN KEY (program_id, source_no) REFERENCES slots (program_id, source_no)
                )
            ''')
            columns = {row['name'] for row in connection.execute('PRAGMA table_info(actuals)')}
            if 'operation_id' not in columns:
                connection.execute('ALTER TABLE actuals ADD COLUMN operation_id TEXT')
            if 'device_receipt_id' not in columns:
                connection.execute('ALTER TABLE actuals ADD COLUMN device_receipt_id TEXT')

    def _receipt(self, row):
        return ActualReceipt(self.feed, row['program_id'], row['source_no'], row['sequence'],
                             row['start_tick'], row['end_tick'], row['kind'], row['content'],
                             row['operation_id'], row['device_receipt_id'])

    def find_first(self, program_id, source_no, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.find_first(program_id, source_no, reader)
        row = connection.execute('''
            SELECT * FROM actuals WHERE program_id = ? AND source_no = ?
        ''', (program_id, source_no)).fetchone()
        return self._receipt(row) if row is not None else None

    def commit_first(self, slot, kind, content, connection):
        cursor = connection.execute('''
            INSERT INTO actuals (program_id, source_no, start_tick, end_tick, kind, content)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (*slot.key, slot.start_tick, slot.end_tick, kind, content))
        return ActualReceipt(self.feed, *slot.key, cursor.lastrowid, slot.start_tick,
                             slot.end_tick, kind, content)

    def commit_device(self, slot, operation, connection):
        existing = self.find_first(*slot.key, connection)
        if existing is not None:
            return existing
        cursor = connection.execute('''
            INSERT INTO actuals (program_id, source_no, start_tick, end_tick, kind, content,
                                 operation_id, device_receipt_id)
            VALUES (?, ?, ?, ?, 'original', ?, ?, ?)
        ''', (slot.program_id, slot.source_no, operation.start_tick, operation.end_tick,
              operation.content, operation.operation_id, operation.device_receipt_id))
        return ActualReceipt(self.feed, slot.program_id, slot.source_no, cursor.lastrowid,
                             operation.start_tick, operation.end_tick, 'original',
                             operation.content, operation.operation_id,
                             operation.device_receipt_id)

    def completed_keys(self):
        with self.database.transaction() as connection:
            return {(row['program_id'], row['source_no']) for row in connection.execute(
                'SELECT program_id, source_no FROM actuals')}

    def list_by_program(self, program_id):
        with self.database.transaction() as connection:
            rows = connection.execute('''
                SELECT * FROM actuals WHERE program_id = ? ORDER BY sequence
            ''', (program_id,))
            return [self._receipt(row) for row in rows]
