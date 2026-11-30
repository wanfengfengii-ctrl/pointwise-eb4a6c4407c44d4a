from edit.decision import CutOutcome, decide_cut
from schedule.lineup import FEEDS


class CutCoordinator:
    def __init__(self, orders, feeds):
        self.orders = orders
        self.feeds = feeds

    def continue_order(self, order):
        if order.outcome != CutOutcome.PENDING:
            self.deliver_outcome(order)
            return order

        target = (order.program_id, order.source_no)
        facts = dict(order.facts)
        for name in FEEDS:
            if facts.get(name) in ('held', 'original', 'silence'):
                continue
            feed = self.feeds[name]
            installed = feed.lineup.find_slot(*target) is not None
            fact = feed.eligibility.hold_original(*target, order.request_id, installed=installed)
            facts[name] = fact if feed.controls.can_confirm(target) else 'unknown'
        order = self.orders.save_progress(order.request_id, facts)
        outcome = decide_cut(order.facts)
        if outcome != CutOutcome.PENDING:
            order = self.orders.save_outcome(order.request_id, outcome)
            self.deliver_outcome(order)
        return order

    def deliver_outcome(self, order):
        if order.delivered or order.outcome == CutOutcome.PENDING:
            return
        for name in FEEDS:
            self.feeds[name].eligibility.apply_cut_outcome(
                order.program_id, order.source_no, order.request_id, order.outcome.value)
        self.orders.mark_delivered(order.request_id)

    def resume_deliveries(self):
        for order in self.orders.undelivered():
            self.deliver_outcome(order)
