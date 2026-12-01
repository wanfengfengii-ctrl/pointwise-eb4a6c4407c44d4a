from dataclasses import dataclass, field
from threading import RLock

from output.eligibility import SlotEligibility
from output.play import PlaybackPending, play_slot
from output.receipts import ActualReceipt, ReceiptStore
from schedule.clock import ClockRegression, FeedClock
from schedule.lineup import LineupStore
from schedule.queue import PlaybackQueue, next_due_slot


class ReplyLost(RuntimeError):
    pass


class PlaybackControls:
    modes = ('hold_action', 'lose_reply', 'withhold_fact')

    def __init__(self, database, enabled):
        self.database = database
        self.enabled = enabled

    def initialize(self):
        if self.enabled:
            with self.database.transaction(write=True) as connection:
                connection.execute('''
                    CREATE TABLE IF NOT EXISTS playback_controls (
                        program_id TEXT NOT NULL, source_no INTEGER NOT NULL, mode TEXT NOT NULL,
                        PRIMARY KEY (program_id, source_no)
                    )
                ''')

    def mode(self, key):
        if not self.enabled:
            return None
        with self.database.transaction() as connection:
            row = connection.execute('''
                SELECT mode FROM playback_controls WHERE program_id = ? AND source_no = ?
            ''', key).fetchone()
        return row['mode'] if row is not None else None

    def set_mode(self, key, operation):
        if not self.enabled or operation not in (*self.modes, 'release'):
            raise ValueError('unknown playback control')
        with self.database.transaction(write=True) as connection:
            if operation == 'release':
                connection.execute('''
                    DELETE FROM playback_controls WHERE program_id = ? AND source_no = ?
                ''', key)
            else:
                connection.execute('''
                    INSERT INTO playback_controls VALUES (?, ?, ?)
                    ON CONFLICT (program_id, source_no) DO UPDATE SET mode = excluded.mode
                ''', (*key, operation))

    def can_confirm(self, key):
        return self.mode(key) not in ('lose_reply', 'withhold_fact')


@dataclass
class FeedOutput:
    lineup: LineupStore
    clock: FeedClock
    queue: PlaybackQueue
    receipts: ReceiptStore
    eligibility: SlotEligibility
    controls: PlaybackControls
    lock: RLock = field(default_factory=RLock, repr=False)

    def execute(self, action):
        slot = action.slot
        if self.lineup.get_installation(slot.program_id).is_trial:
            raise PlaybackPending('shared-air trial slots only play through /shared-air')
        mode = self.controls.mode(action.slot.key)
        if mode == 'hold_action' and self.receipts.find_first(*action.slot.key) is None:
            raise PlaybackPending('queued action is held')
        receipt, new = play_slot(action, self.eligibility, self.receipts)
        if new:
            self.clock.save_tick(action.slot.start_tick)
            if mode == 'lose_reply':
                raise ReplyLost('first playback committed before reply loss')
        return receipt, new

    def replay(self, slot):
        with self.lock:
            if self.lineup.get_installation(slot.program_id).is_trial:
                raise PlaybackPending('shared-air trial slots cannot replay through the road queue')
            action = self.queue.load(slot)
            if action is None:
                raise KeyError('slot has no queued action')
            completed = self.receipts.completed_keys() | self.lineup.settled_keys()
            if slot.key not in completed:
                due = next_due_slot(self.lineup.list_slots(), completed, slot.start_tick)
                if due != slot:
                    raise ClockRegression('a prior slot must be processed first')
            return self.execute(action)


@dataclass
class AdvanceResult:
    tick: int
    status: str
    played: list[ActualReceipt]

    def to_dict(self):
        return {'tick': self.tick, 'status': self.status,
                'played': [receipt.to_dict() for receipt in self.played]}


def advance_feed(feed, target_tick):
    with feed.lock:
        current = feed.clock.check_target(target_tick)
        completed = feed.receipts.completed_keys() | feed.lineup.settled_keys()
        slots = feed.lineup.list_slots()
        played = []
        while (slot := next_due_slot(slots, completed, target_tick)) is not None:
            action = feed.queue.stage(slot)
            if feed.lineup.get_installation(slot.program_id).is_trial:
                reached = max(current, slot.start_tick - 1)
                feed.clock.save_tick(reached)
                return AdvanceResult(reached, 'pending', played)
            try:
                receipt, new = feed.execute(action)
            except PlaybackPending:
                reached = max(current, slot.start_tick - 1)
                feed.clock.save_tick(reached)
                return AdvanceResult(reached, 'pending', played)
            completed.add(slot.key)
            current = max(current, slot.start_tick)
            if new:
                played.append(receipt)
        feed.clock.save_tick(target_tick)
        return AdvanceResult(target_tick, 'advanced', played)
