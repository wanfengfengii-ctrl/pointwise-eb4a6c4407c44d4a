from dataclasses import dataclass

from output.receipts import ActualReceipt
from schedule.lineup import FEEDS


@dataclass
class CoverageResult:
    by_source: dict[int, dict[str, ActualReceipt | dict]]
    missing: list[dict]

    @property
    def complete(self):
        return not self.missing


def check_coverage(program_id, sources, histories, settled=None):
    settled = settled or {}
    by_source = {source.source_no: {} for source in sources}
    for feed in FEEDS:
        for receipt in histories[feed]:
            if (receipt.feed == feed and receipt.program_id == program_id
                    and receipt.source_no in by_source):
                by_source[receipt.source_no][feed] = receipt
        for source_no in settled.get(feed, set()):
            if source_no in by_source and feed not in by_source[source_no]:
                by_source[source_no][feed] = {'status': 'missed'}
    missing = [{'source_no': source.source_no, 'feed': feed}
               for source in sources for feed in FEEDS if feed not in by_source[source.source_no]]
    return CoverageResult(by_source, missing)
