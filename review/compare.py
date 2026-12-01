from dataclasses import asdict, dataclass

from output.play import build_silence
from output.receipts import ActualReceipt
from program.sequence import SourceSegment
from schedule.lineup import FEEDS


@dataclass
class ReviewRow:
    source: SourceSegment
    actual: dict[str, ActualReceipt | dict]
    cuts: list[dict]
    comparison: str

    @staticmethod
    def _actual_dict(entry):
        if isinstance(entry, ActualReceipt):
            return entry.to_dict()
        return dict(entry)

    def to_dict(self):
        return {'source': asdict(self.source), 'cuts': self.cuts, 'comparison': self.comparison,
                'actual': {feed: self._actual_dict(entry) for feed, entry in self.actual.items()}}


def classify_content_difference(source, actual):
    receipts = [actual[feed] for feed in FEEDS]
    if any(isinstance(receipt, dict) and receipt.get('status') == 'missed' for receipt in receipts):
        return 'content_difference'
    if any(receipt.duration != source.duration for receipt in receipts):
        return 'content_difference'
    if all(receipt.kind == 'original' and receipt.content == source.content for receipt in receipts):
        return 'both_original'
    silence = build_silence(source.duration)
    if all(receipt.kind == 'silence' and receipt.content == silence for receipt in receipts):
        return 'both_silence'
    return 'content_difference'


def build_review_rows(sources, coverage, final_orders):
    cuts_by_source = {}
    for order in final_orders:
        cuts_by_source.setdefault(order.source_no, []).append(order.to_dict())
    rows = []
    for source in sources:
        actual = coverage.by_source[source.source_no]
        rows.append(ReviewRow(source, actual, cuts_by_source.get(source.source_no, []),
                              classify_content_difference(source, actual)))
    return rows
