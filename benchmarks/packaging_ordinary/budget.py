"""Stop an attempt when an observed cumulative usage receipt crosses its registered boundary."""
from agents import save_json
from warm_session import Session


class ReceiptLimit(Exception):
    pass


class ReceiptMeter:
    def __init__(self, registration, private, thread):
        self.registration = registration
        self.private = private
        self.thread = thread
        self.last = (0, 0)
        self.count = 0

    def observe(self, event):
        p = event.get("params", {})
        if event.get("method") != "thread/tokenUsage/updated" or p.get("threadId") != self.thread:
            return
        usage = p["tokenUsage"]["total"]
        current = (usage["inputTokens"], usage["outputTokens"])
        if current == self.last:
            return
        if any(a < b for a,b in zip(current,self.last)):
            raise ValueError("non-monotonic cumulative usage receipt")
        self.count += 1
        self.last = current
        tokens = sum(current)
        save_json(self.private / "budget.json", dict(thread_id=self.thread, turn_id=p.get("turnId"),
                  distinct_usage_updates=self.count, observed_input_plus_output=tokens, cumulative=usage))
        if self.count >= self.registration["max_observed_responses"] or tokens >= self.registration["max_observed_tokens"]:
            raise ReceiptLimit("observed provider usage boundary")


class BudgetSession(Session):
    """Reuse the already-started real transport and its event loop."""
    def __init__(self, active, registration, private):
        super().__init__(active.process, active.events, active.private)
        self.thread, self.sequence, self.total = active.thread, active.sequence, active.total
        self.meter = ReceiptMeter(registration, private, self.thread)

    def event(self, deadline):
        event = super().event(deadline)
        self.meter.observe(event)
        return event
