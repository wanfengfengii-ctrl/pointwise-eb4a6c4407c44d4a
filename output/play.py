class PlaybackPending(RuntimeError):
    pass


def build_silence(duration):
    return f'silence:{duration}'


def play_slot(action, eligibility, receipts):
    slot = action.slot
    with receipts.database.transaction(write=True) as connection:
        first = receipts.find_first(*slot.key, connection)
        if first is not None:
            return first, False
        kind = eligibility.inspect_slot(slot, connection)
        if kind == 'pending':
            raise PlaybackPending(f'waiting at {slot.program_id} source {slot.source_no}')
        content = build_silence(slot.duration) if kind == 'silence' else action.queued_original
        return receipts.commit_first(slot, kind, content, connection), True
