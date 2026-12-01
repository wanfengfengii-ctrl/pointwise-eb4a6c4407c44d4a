from edit.orders import OrderIdentityConflict


class CutRequestConflict(RuntimeError):
    pass


def request_cut(catalog, orders, coordinator, air_store, request_id, program_id, source_no):
    existing = orders.find_order(request_id)
    if existing is None:
        catalog.get_source(program_id, source_no)
        if air_store.is_trial(program_id):
            raise CutRequestConflict('shared-air trial programs do not accept ordinary cuts')
    elif (existing.program_id, existing.source_no) != (program_id, source_no):
        raise CutRequestConflict(f'request already bound: {request_id}')
    try:
        order = orders.bind_order(request_id, program_id, source_no)
    except OrderIdentityConflict as error:
        raise CutRequestConflict(str(error)) from error
    return coordinator.continue_order(order).to_dict()


def get_cut_status(orders, coordinator, request_id):
    order = orders.find_order(request_id)
    if order is None:
        raise KeyError(f'unknown request: {request_id}')
    return coordinator.continue_order(order).to_dict()
