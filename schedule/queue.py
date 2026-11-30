from dataclasses import dataclass

from schedule.slots import Slot


@dataclass(frozen=True)
class QueuedAction:
    slot: Slot
    queued_original: str


def next_due_slot(slots, completed, target_tick):
    for slot in slots:
        if slot.start_tick > target_tick:
            break
        if slot.key not in completed:
            return slot
    return None


class PlaybackQueue:
    def __init__(self, database):
        self.database = database

    def initialize(self):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS queued_actions (
                    program_id TEXT NOT NULL, source_no INTEGER NOT NULL, original TEXT NOT NULL,
                    PRIMARY KEY (program_id, source_no),
                    FOREIGN KEY (program_id, source_no) REFERENCES slots (program_id, source_no)
                )
            ''')

    def _load(self, slot, connection):
        row = connection.execute('''
            SELECT original FROM queued_actions WHERE program_id = ? AND source_no = ?
        ''', slot.key).fetchone()
        return QueuedAction(slot, row['original']) if row is not None else None

    def stage(self, slot):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                INSERT INTO queued_actions VALUES (?, ?, ?) ON CONFLICT DO NOTHING
            ''', (*slot.key, slot.original))
            return self._load(slot, connection)

    def load(self, slot):
        with self.database.transaction() as connection:
            return self._load(slot, connection)
