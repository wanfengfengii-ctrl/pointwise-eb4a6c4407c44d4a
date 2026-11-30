from enum import StrEnum

from schedule.lineup import FEEDS


class CutOutcome(StrEnum):
    PENDING = 'pending'
    TOO_LATE = 'too_late'
    SUCCESS = 'success'


def decide_cut(facts):
    if any(facts.get(feed) in ('original', 'silence') for feed in FEEDS):
        return CutOutcome.TOO_LATE
    if all(facts.get(feed) == 'held' for feed in FEEDS):
        return CutOutcome.SUCCESS
    return CutOutcome.PENDING
