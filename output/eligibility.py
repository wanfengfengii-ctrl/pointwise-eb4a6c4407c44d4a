class SlotEligibility:
    def __init__(self, database, receipts):
        self.database = database
        self.receipts = receipts

    def initialize(self):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS cut_holds (
                    program_id TEXT NOT NULL, source_no INTEGER NOT NULL, request_id TEXT NOT NULL,
                    PRIMARY KEY (program_id, source_no, request_id)
                )
            ''')
            connection.execute('''
                CREATE TABLE IF NOT EXISTS cut_mutes (
                    program_id TEXT NOT NULL, source_no INTEGER NOT NULL,
                    PRIMARY KEY (program_id, source_no)
                )
            ''')

    def inspect_slot(self, slot, connection):
        if connection.execute('''
            SELECT 1 FROM cut_holds WHERE program_id = ? AND source_no = ? LIMIT 1
        ''', slot.key).fetchone() is not None:
            return 'pending'
        if connection.execute('''
            SELECT 1 FROM cut_mutes WHERE program_id = ? AND source_no = ?
        ''', slot.key).fetchone() is not None:
            return 'silence'
        return 'original'

    def hold_original(self, program_id, source_no, request_id, *, installed):
        with self.database.transaction(write=True) as connection:
            first = self.receipts.find_first(program_id, source_no, connection)
            if first is not None:
                return first.kind
            # A request received before installation also keeps that future slot from airing.
            connection.execute('''
                INSERT INTO cut_holds VALUES (?, ?, ?) ON CONFLICT DO NOTHING
            ''', (program_id, source_no, request_id))
            return 'held' if installed else 'unknown'

    def apply_cut_outcome(self, program_id, source_no, request_id, outcome):
        identity = (program_id, source_no, request_id)
        with self.database.transaction(write=True) as connection:
            if outcome == 'success':
                connection.execute('''
                    INSERT INTO cut_mutes (program_id, source_no)
                    SELECT program_id, source_no FROM cut_holds
                    WHERE program_id = ? AND source_no = ? AND request_id = ?
                    ON CONFLICT DO NOTHING
                ''', identity)
            connection.execute('''
                DELETE FROM cut_holds WHERE program_id = ? AND source_no = ? AND request_id = ?
            ''', identity)
