from schedule.slots import Slot


FEEDS = ('fast', 'slow')


def require_feed(name):
    if name not in FEEDS:
        raise KeyError(f'unknown feed: {name}')
    return name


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
            connection.execute('''
                CREATE TABLE IF NOT EXISTS slots (
                    program_id TEXT REFERENCES installations NOT NULL,
                    source_no INTEGER NOT NULL, start_tick INTEGER NOT NULL,
                    end_tick INTEGER NOT NULL CHECK (end_tick > start_tick), original TEXT NOT NULL,
                    PRIMARY KEY (program_id, source_no), UNIQUE (start_tick)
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

    def save_installation(self, program_id, start_tick, delay, slots, connection):
        result = connection.execute('''
            INSERT INTO installations VALUES (?, ?, ?) ON CONFLICT DO NOTHING
        ''', (program_id, start_tick, delay))
        if result.rowcount == 0:
            return False
        connection.executemany('''
            INSERT INTO slots (program_id, source_no, start_tick, end_tick, original)
            VALUES (?, ?, ?, ?, ?)
        ''', [(slot.program_id, slot.source_no, slot.start_tick, slot.end_tick, slot.original)
              for slot in slots])
        return True
