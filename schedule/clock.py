class ClockRegression(RuntimeError):
    pass


class FeedClock:
    def __init__(self, database):
        self.database = database

    def initialize(self):
        with self.database.transaction(write=True) as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS feed_clock (
                    id INTEGER PRIMARY KEY CHECK (id = 1), tick INTEGER NOT NULL
                )
            ''')
            connection.execute('INSERT INTO feed_clock VALUES (1, -1) ON CONFLICT DO NOTHING')

    def read_tick(self, connection=None):
        if connection is None:
            with self.database.transaction() as reader:
                return self.read_tick(reader)
        return connection.execute('SELECT tick FROM feed_clock WHERE id = 1').fetchone()['tick']

    def check_target(self, target_tick):
        current = self.read_tick()
        if target_tick < current:
            raise ClockRegression(f'target {target_tick} precedes current tick {current}')
        return current

    def save_tick(self, tick):
        with self.database.transaction(write=True) as connection:
            connection.execute('UPDATE feed_clock SET tick = max(tick, ?) WHERE id = 1', (tick,))
