from schedule.slots import build_slots, windows_overlap


class InstallConflict(RuntimeError):
    pass


def install_program(catalog, lineup, clock, program_id, start_tick, delay):
    slots = build_slots(lineup.feed, program_id, catalog.get_program(program_id), start_tick, delay)
    with lineup.database.transaction(write=True) as connection:
        if slots[0].start_tick <= clock.read_tick(connection):
            raise InstallConflict('installation starts at or before the road clock')
        existing = lineup.list_slots(connection)
        for candidate in slots:
            conflict = next((old for old in existing if windows_overlap(candidate, old)), None)
            if conflict is not None:
                raise InstallConflict(f'slot overlaps {conflict.program_id} source {conflict.source_no}')
        if not lineup.save_installation(program_id, start_tick, delay, slots, connection):
            raise InstallConflict(f'program is already installed: {program_id}')
    return {'feed': lineup.feed, 'program_id': program_id, 'start_tick': start_tick,
            'delay': delay, 'slots': [slot.to_dict() for slot in slots]}
