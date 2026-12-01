from dataclasses import dataclass

from schedule.slots import Slot


FEEDS = ('fast', 'slow')


def require_feed(name):
    if name not in FEEDS:
        raise KeyError(f'unknown feed: {name}')
    return name


@dataclass(frozen=True)
class Installation:
    program_id: str
    start_tick: int
    delay: int
    shared: bool
    latest_tick: int | None

    @property
    def is_trial(self):
        return self.shared


class LineupStore:
    def __init__(self, feed, database):
        self.feed = require_feed(feed)
        self.database = database

    def initialize(self):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS installations (
                    program_id TEXT PRIMARY KEY, start_tick INTEGER NOT NULL, delay INTEGER NOT NULL
                )
            ''')
            columns = {row['name'] for row in connection.execute('PRAGMA table_info(installations)')}
            if 'shared' not in columns:
                connection.execute('ALTER TABLE installations ADD COLUMN shared INTEGER NOT NULL DEFAULT 0')
            if 'latest_tick' not in columns:
                connection.execute('ALTER TABLE installations ADD COLUMN latest_tick INTEGER')
            connection.execute('''
                CREATE TABLE IF NOT EXISTS slots (
                    program_id TEXT REFERENCES installations NOT NULL,
                    source_no INTEGER NOT NULL, start_tick INTEGER NOT NULL,
                    end_tick INTEGER NOT NULL CHECK (end_tick > start_tick), original TEXT NOT NULL,
                    PRIMARY KEY (program_id, source_no), UNIQUE (start_tick)
                )
            ''')
            connection.execute('''
                CREATE TABLE IF NOT EXISTS air_settlements (
                    program_id TEXT NOT NULL, source_no INTEGER NOT NULL,
                    PRIMARY KEY (program_id, source_no),
                    FOREIGN KEY (program_id, source_no) REFERENCES slots (program_id, source_no)
                )
            ''')

    def list_slots(self, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.list_slots(reader)
        rows = connection.execute('''
            SELECT program_id, source_no, start_tick, end_tick, original
            FROM slots ORDER BY start_tick
        ''')
        return [Slot(self.feed, **row) for row in rows]

    def find_slot(self, program_id, source_no):
        with self.database.transaction() as connection:
            row = connection.execute('''
                SELECT program_id, source_no, start_tick, end_tick, original FROM slots
                WHERE program_id = ? AND source_no = ?
            ''', (program_id, source_no)).fetchone()
        return Slot(self.feed, **row) if row is not None else None

    def get_installation(self, program_id, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.get_installation(program_id, reader)
        row = connection.execute('''
            SELECT program_id, start_tick, delay, shared, latest_tick
            FROM installations WHERE program_id = ?
        ''', (program_id,)).fetchone()
        if row is None:
            return None
        return Installation(row['program_id'], row['start_tick'], row['delay'],
                            bool(row['shared']), row['latest_tick'])

    def save_installation(self, program_id, start_tick, delay, slots, connection,
                          *, shared=False, latest_tick=None):
        result = connection.execute('''
            INSERT INTO installations (program_id, start_tick, delay, shared, latest_tick)
            VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING
        ''', (program_id, start_tick, delay, 1 if shared else 0, latest_tick))
        if result.rowcount == 0:
            return False
        connection.executemany('''
            INSERT INTO slots (program_id, source_no, start_tick, end_tick, original)
            VALUES (?, ?, ?, ?, ?)
        ''', [(slot.program_id, slot.source_no, slot.start_tick, slot.end_tick, slot.original)
              for slot in slots])
        return True

    def is_settled(self, program_id, source_no, connection):
        return connection.execute('''
            SELECT 1 FROM air_settlements WHERE program_id = ? AND source_no = ?
        ''', (program_id, source_no)).fetchone() is not None

    def settle_slot(self, slot, connection):
        connection.execute('''
            INSERT INTO air_settlements (program_id, source_no) VALUES (?, ?) ON CONFLICT DO NOTHING
        ''', slot.key)

    def settled_keys(self):
        with self.database.transaction() as connection:
            return {(row['program_id'], row['source_no'])
                    for row in connection.execute('SELECT program_id, source_no FROM air_settlements')}
