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

    @property
    def duration(self):
        return self.end_tick - self.start_tick

    def to_dict(self):
        return dict(asdict(self), duration=self.duration)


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

    def find_first(self, program_id, source_no, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.find_first(program_id, source_no, reader)
        row = connection.execute('''
            SELECT * FROM actuals WHERE program_id = ? AND source_no = ?
        ''', (program_id, source_no)).fetchone()
        return ActualReceipt(self.feed, **row) if row is not None else None

    def commit_first(self, slot, kind, content, connection):
        cursor = connection.execute('''
            INSERT INTO actuals (program_id, source_no, start_tick, end_tick, kind, content)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (*slot.key, slot.start_tick, slot.end_tick, kind, content))
        return ActualReceipt(self.feed, *slot.key, cursor.lastrowid, slot.start_tick,
                             slot.end_tick, kind, content)

    def completed_keys(self):
        with self.database.transaction() as connection:
            return {(row['program_id'], row['source_no']) for row in connection.execute(
                'SELECT program_id, source_no FROM actuals')}

    def list_by_program(self, program_id):
        with self.database.transaction() as connection:
            rows = connection.execute('''
                SELECT * FROM actuals WHERE program_id = ? ORDER BY sequence
            ''', (program_id,))
            return [ActualReceipt(self.feed, **row) for row in rows]
