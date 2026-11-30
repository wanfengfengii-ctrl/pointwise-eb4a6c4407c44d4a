from dataclasses import dataclass

from storage import MAX_INTEGER


@dataclass(frozen=True)
class Slot:
    feed: str
    program_id: str
    source_no: int
    start_tick: int
    end_tick: int
    original: str

    @property
    def key(self):
        return self.program_id, self.source_no

    @property
    def duration(self):
        return self.end_tick - self.start_tick

    def to_dict(self):
        return {'feed': self.feed, 'program_id': self.program_id, 'source_no': self.source_no,
                'start_tick': self.start_tick, 'end_tick': self.end_tick, 'duration': self.duration}


def build_slots(feed, program_id, sources, start_tick, delay):
    tick = start_tick + delay
    slots = []
    for source in sources:
        end_tick = tick + source.duration
        if end_tick > MAX_INTEGER:
            raise ValueError('slot end exceeds the tick range')
        slots.append(Slot(feed, program_id, source.source_no, tick, end_tick, source.content))
        tick = end_tick
    return slots


def windows_overlap(first, second):
    return first.start_tick < second.end_tick and second.start_tick < first.end_tick
