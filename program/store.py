from program.clips import ApprovedClip
from program.sequence import SourceSegment


class ProgramExists(RuntimeError):
    pass


class ProgramStore:
    def __init__(self, database):
        self.database = database

    def initialize(self, clips):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS approved_clips (
                    clip_id TEXT PRIMARY KEY, origin TEXT NOT NULL, content TEXT NOT NULL
                )
            ''')
            connection.execute('CREATE TABLE IF NOT EXISTS programs (program_id TEXT PRIMARY KEY)')
            connection.execute('''
                CREATE TABLE IF NOT EXISTS sources (
                    program_id TEXT REFERENCES programs NOT NULL,
                    source_no INTEGER NOT NULL, clip_id TEXT NOT NULL,
                    origin TEXT NOT NULL, content TEXT NOT NULL,
                    duration INTEGER NOT NULL CHECK (duration > 0),
                    PRIMARY KEY (program_id, source_no)
                )
            ''')
            connection.executemany('''
                INSERT INTO approved_clips (clip_id, origin, content) VALUES (?, ?, ?)
                ON CONFLICT (clip_id) DO NOTHING
            ''', [(clip.clip_id, clip.origin, clip.content) for clip in clips])

    def load_clip(self, clip_id, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.load_clip(clip_id, reader)
        row = connection.execute('''
            SELECT clip_id, origin, content FROM approved_clips WHERE clip_id = ?
        ''', (clip_id,)).fetchone()
        return ApprovedClip(**row) if row is not None else None

    def insert_manifest(self, program_id, sources, connection):
        inserted = connection.execute('''
            INSERT INTO programs (program_id) VALUES (?) ON CONFLICT DO NOTHING
        ''', (program_id,))
        if inserted.rowcount == 0:
            raise ProgramExists(f'program is already frozen: {program_id}')
        connection.executemany('''
            INSERT INTO sources (program_id, source_no, clip_id, origin, content, duration)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', [(program_id, source.source_no, source.clip_id, source.origin, source.content,
              source.duration) for source in sources])

    def load_manifest(self, program_id):
        with self.database.transaction() as connection:
            if connection.execute('SELECT 1 FROM programs WHERE program_id = ?',
                                  (program_id,)).fetchone() is None:
                return None
            rows = connection.execute('''
                SELECT source_no, clip_id, origin, content, duration
                FROM sources WHERE program_id = ? ORDER BY source_no
            ''', (program_id,))
            return [SourceSegment(**row) for row in rows]
