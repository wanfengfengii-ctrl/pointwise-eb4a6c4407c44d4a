import json


class ReportConflict(RuntimeError):
    pass


class ReportStore:
    def __init__(self, database):
        self.database = database

    def initialize(self):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS reports (
                    report_id TEXT PRIMARY KEY, program_id TEXT REFERENCES programs NOT NULL,
                    body TEXT
                )
            ''')

    def _find(self, report_id, connection):
        return connection.execute('SELECT * FROM reports WHERE report_id = ?', (report_id,)).fetchone()

    def program_for(self, report_id):
        with self.database.transaction() as connection:
            row = self._find(report_id, connection)
            return row['program_id'] if row is not None else None

    def bind_report(self, report_id, program_id):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                INSERT INTO reports (report_id, program_id) VALUES (?, ?) ON CONFLICT DO NOTHING
            ''', (report_id, program_id))
            row = self._find(report_id, connection)
            if row['program_id'] != program_id:
                raise ReportConflict(f'report already bound: {report_id}')
            return json.loads(row['body']) if row['body'] is not None else None

    def save_sealed(self, report_id, body):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                UPDATE reports SET body = ? WHERE report_id = ? AND body IS NULL
            ''', (json.dumps(body, ensure_ascii=False), report_id))
            return json.loads(self._find(report_id, connection)['body'])

    def get_sealed(self, report_id):
        with self.database.transaction() as connection:
            row = self._find(report_id, connection)
            if row is None or row['body'] is None:
                raise KeyError(f'no sealed report: {report_id}')
            return json.loads(row['body'])
