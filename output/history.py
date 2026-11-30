from schedule.lineup import require_feed


def list_played(catalog, receipt_stores, feed, program_id):
    require_feed(feed)
    catalog.get_program(program_id)
    return receipt_stores[feed].list_by_program(program_id)
