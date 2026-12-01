from output.history import list_played
from review.compare import build_review_rows
from review.coverage import check_coverage
from review.reports import ReportConflict
from schedule.lineup import FEEDS


def seal_review(catalog, receipt_stores, feeds, orders, reports, report_id, program_id):
    bound_program = reports.program_for(report_id)
    if bound_program is not None and bound_program != program_id:
        raise ReportConflict(f'report already bound: {report_id}')
    sources = catalog.get_program(program_id)
    sealed = reports.bind_report(report_id, program_id)
    if sealed is not None:
        return sealed
    actuals = {feed: list_played(catalog, receipt_stores, feed, program_id) for feed in FEEDS}
    settled = {
        feed: {source_no for (program, source_no) in feeds[feed].lineup.settled_keys()
               if program == program_id}
        for feed in FEEDS
    }
    coverage = check_coverage(program_id, sources, actuals, settled)
    identity = {'report_id': report_id, 'program_id': program_id}
    if not coverage.complete:
        return dict(identity, status='pending', missing=coverage.missing)
    rows = build_review_rows(sources, coverage, orders.list_final_by_program(program_id))
    return reports.save_sealed(report_id, dict(identity, status='sealed',
                                             rows=[row.to_dict() for row in rows]))
