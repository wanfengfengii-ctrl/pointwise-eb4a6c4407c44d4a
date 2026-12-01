from storage import MAX_INTEGER
from schedule.slots import build_slots, windows_overlap


class InstallConflict(RuntimeError):
    pass


def parse_shared_air(shared_air):
    if shared_air is None:
        return False, None
    if not isinstance(shared_air, dict):
        raise ValueError('shared_air must be an object')
    value = shared_air.get('latest_tick')
    if type(value) is not int or not 0 <= value <= MAX_INTEGER:
        raise ValueError('shared_air.latest_tick must be an integer in the tick range')
    return True, value


def install_program(catalog, lineup, clock, air_store, orders,
                    program_id, start_tick, delay, shared_air=None):
    trial, latest_tick = parse_shared_air(shared_air)
    sources = catalog.get_program(program_id)
    slots = build_slots(lineup.feed, program_id, sources, start_tick, delay)

    # The first installation fixes the program mode; the desk-side registry keeps both feeds aligned.
    if air_store.is_trial(program_id) and not trial:
        raise InstallConflict(
            f'trial and ordinary installations cannot share a program: {program_id}')
    if trial and air_store.is_ordinary(program_id):
        raise InstallConflict(
            f'trial and ordinary installations cannot share a program: {program_id}')
    if trial:
        if len(sources) != 1:
            raise InstallConflict('a shared-air trial program must have exactly one source')
        earliest = slots[0].start_tick
        if latest_tick < earliest:
            raise InstallConflict('latest_tick must not precede the earliest on-air tick')
        if latest_tick + sources[0].duration > MAX_INTEGER:
            raise InstallConflict('latest on-air tick cannot fit the program length')
        if orders.exists_for_program(program_id):
            raise InstallConflict('a cut order is already accepted for the program')

    with lineup.database.transaction(write=True) as connection:
        prior = lineup.get_installation(program_id, connection)
        if prior is not None and prior.is_trial != trial:
            raise InstallConflict(
                f'trial and ordinary installations cannot share a program: {program_id}')
        if slots[0].start_tick <= clock.read_tick(connection):
            raise InstallConflict('installation starts at or before the road clock')
        existing = lineup.list_slots(connection)
        for candidate in slots:
            conflict = next((old for old in existing if windows_overlap(candidate, old)), None)
            if conflict is not None:
                raise InstallConflict(f'slot overlaps {conflict.program_id} source {conflict.source_no}')
        if not lineup.save_installation(program_id, start_tick, delay, slots, connection,
                                        shared=trial, latest_tick=latest_tick):
            raise InstallConflict(f'program is already installed: {program_id}')
    with air_store.database.transaction(write=True) as connection:
        if trial:
            air_store.register_trial(program_id, connection)
        else:
            air_store.register_ordinary(program_id, connection)
    result = {'feed': lineup.feed, 'program_id': program_id, 'start_tick': start_tick,
              'delay': delay, 'slots': [slot.to_dict() for slot in slots]}
    if trial:
        result['shared_air'] = {'latest_tick': latest_tick}
    return result
